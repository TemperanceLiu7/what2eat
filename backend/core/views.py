"""业务视图。

统一约定：
- 成功走 ``ok(data, message)``，失败 ``raise ApiError(code, message)``；
- 需要「已核验 / 未被禁言」的地方用 ``core.permissions`` 里的守卫，
  错误码与前端 error 表一一对应（UNVERIFIED / BANNED / ALREADY_VOTED /
  VOTE_CLOSED / INVALID_DATA）；
- 列表接口统一分页 ``{items,total,page,page_size,pages}``。

四条核心接口（完整实现，带事务 / 权重 / 竞态处理）：
``GET /dishes/random/``、``POST /checkins/``、``POST /votes/{id}/cast/``、
``POST /auth/bind-student/``。
"""
from __future__ import annotations

import random
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, Value
from django.db.models.functions import Greatest
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer as JWTRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers

from .authentication import OptionalJWTAuthentication
from .images import save_base64_image
from .models import (
    Checkin,
    Dish,
    DishComment,
    DishTag,
    Favorite,
    Like,
    MediaBlob,
    Report,
    Shop,
    TargetType,
    User,
    Vote,
    VoteRecord,
)
from .pagination import EnvelopePagination
from .permissions import (
    ensure_authenticated,
    ensure_can_publish,
    ensure_can_record_private,
    ensure_verified,
)
from .responses import (
    ALREADY_VOTED,
    BANNED,
    FORBIDDEN,
    INVALID_DATA,
    NOT_FOUND,
    UNAUTHORIZED,
    VOTE_CLOSED,
    ApiError,
    ok,
)
from .vision import VisionError, provider_ready, recognize  # noqa: E402
from .serializers import (
    BindStudentSerializer,
    CheckinCreateSerializer,
    CheckinSerializer,
    DishCommentCreateSerializer,
    DishCommentSerializer,
    DishSerializer,
    LoginSerializer,
    RegisterSerializer,
    ReportCreateSerializer,
    ReportSerializer,
    ToggleTargetSerializer,
    UserProfileSerializer,
    VoteCastSerializer,
    VoteCreateSerializer,
    VoteSerializer,
)

TARGET_MODELS = {
    TargetType.DISH: Dish,
    TargetType.SHOP: Shop,
    TargetType.CHECKIN: Checkin,
    TargetType.USER: User,
}
VALID_SOURCES = {"all", *Shop.Type.values}
# 「想吃·吃过」是跟个人数据挂钩的伪来源（点赞∪收藏∪打卡过的菜），不是档口类型
PERSONAL_SOURCES = {"mine"}
ALL_SOURCES = VALID_SOURCES | PERSONAL_SOURCES
# 评论正文上限：按字符算（emoji 算 1 个），与前端 [...text].length 口径一致
COMMENT_TEXT_MAX = 100

# --- 接口文档用的公共片段 -------------------------------------------------
ENVELOPE = OpenApiResponse(
    OpenApiTypes.OBJECT, description="统一信封：{ok: true, data: {...}, message: ''}"
)
FAIL_ENVELOPE = OpenApiResponse(
    OpenApiTypes.OBJECT, description="失败信封：{ok: false, code: 'XXX', message: '中文提示'}"
)
PAGINATION_PARAMS = [
    OpenApiParameter("page", OpenApiTypes.INT, description="页码，默认 1"),
    OpenApiParameter("page_size", OpenApiTypes.INT, description="每页条数，默认 10，最大 100"),
]
SOURCE_PARAM = OpenApiParameter(
    "source",
    OpenApiTypes.STR,
    description="来源：all / canteen / takeout / restaurant / night；以及个人伪来源 mine（想吃·吃过 = 点赞 ∪ 收藏 ∪ 自己记录过的菜），需要登录。",
)
TAG_PARAM = OpenApiParameter(
    "tag",
    OpenApiTypes.STR,
    description="二级标签（口味/温度，可重复传，多个取交集）：微辣 / 偏甜 / 热乎的",
)
CATEGORY_PARAM = OpenApiParameter(
    "category",
    OpenApiTypes.STR,
    description="一级标签（每道菜必有一个）：美食 / 奶茶 / 甜点",
)
PRICE_MIN_PARAM = OpenApiParameter(
    "price_min",
    OpenApiTypes.NUMBER,
    description="价位下限（元，含端点）；只传一头就是单边限制",
)
PRICE_MAX_PARAM = OpenApiParameter(
    "price_max",
    OpenApiTypes.NUMBER,
    description="价位上限（元，含端点）；0-10 元就传 price_max=10",
)


def parse_tags(request) -> list[str]:
    """把 ?tag=微辣&tag=热乎的 和 ?tag=微辣,热乎的 两种写法都归一成列表。"""
    raw: list[str] = []
    for value in request.query_params.getlist("tag") + request.query_params.getlist("taste"):
        raw.extend(str(value).split(","))
    tags: list[str] = []
    for item in raw:
        name = item.strip()
        if name and name not in tags:
            tags.append(name)
    return tags


def parse_category(request) -> str:
    """一级标签参数：?category=美食（也认 ?group=）。"""
    return (
        request.query_params.get("category") or request.query_params.get("group") or ""
    ).strip()


def filter_by_category(queryset, category: str):
    """按一级标签硬过滤：只留下带这个一级标签的菜。"""
    if not category:
        return queryset
    return queryset.filter(
        tags__kind=DishTag.Kind.CATEGORY, tags__name=category
    ).distinct()


def parse_price_range(request) -> tuple[Decimal | None, Decimal | None]:
    """价位区间：``?price_min=0&price_max=10``，两端都含。

    只传一头表示单边限制（如 ``price_max=10`` 就是「10 块以内」），都不传则不限。
    非数字或下限大于上限都按参数错误处理，避免静默抽错价位。
    """
    def read(name: str) -> Decimal | None:
        raw = (request.query_params.get(name) or "").strip()
        if not raw:
            return None
        try:
            value = Decimal(raw)
        except (InvalidOperation, ValueError):
            raise ApiError(INVALID_DATA, f"{name} 必须是数字（元）")
        if not value.is_finite():
            raise ApiError(INVALID_DATA, f"{name} 必须是数字（元）")
        if value < 0:
            raise ApiError(INVALID_DATA, f"{name} 不能是负数")
        return value.quantize(Decimal("0.01"))

    low, high = read("price_min"), read("price_max")
    if low is not None and high is not None and low > high:
        raise ApiError(INVALID_DATA, "price_min 不能大于 price_max")
    return low, high


def format_price_range(low: Decimal | None, high: Decimal | None) -> str:
    """把区间写成中文，用在「没抽到」的提示里。"""

    def money(value: Decimal) -> str:
        # 12.00 → 12、9.50 → 9.5，避免提示里出现一串小数点
        text = format(value, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text

    if low is not None and high is not None:
        return f"{money(low)}–{money(high)} 元"
    if low is not None:
        return f"{money(low)} 元以上"
    if high is not None:
        return f"{money(high)} 元以内"
    return "不限价位"


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------
def issue_tokens(user: User) -> dict:
    """签发 JWT；``token`` 是给前端 localStorage 直接用的 access。"""
    refresh = RefreshToken.for_user(user)
    access = str(refresh.access_token)
    return {"token": access, "access": access, "refresh": str(refresh)}


def resolve_target(target_type: str, target_id: int):
    """多态目标校验：dish/shop/checkin/user 必须真实存在。"""
    model = TARGET_MODELS.get(target_type)
    if model is None:
        raise ApiError(INVALID_DATA, "target_type 不合法")
    obj = model.objects.filter(pk=target_id).first()
    if obj is None:
        raise ApiError(INVALID_DATA, "操作对象不存在或已删除")
    return obj


def liked_dish_ids(user, dish_ids) -> set[int]:
    if not user or not getattr(user, "is_authenticated", False) or not dish_ids:
        return set()
    return set(
        Like.objects.filter(
            user=user, target_type=TargetType.DISH, target_id__in=list(dish_ids)
        ).values_list("target_id", flat=True)
    )


def favorited_dish_ids(user, dish_ids) -> set[int]:
    if not user or not getattr(user, "is_authenticated", False) or not dish_ids:
        return set()
    return set(
        Favorite.objects.filter(
            user=user, target_type=TargetType.DISH, target_id__in=list(dish_ids)
        ).values_list("target_id", flat=True)
    )


def dish_context(request, dishes) -> dict:
    ids = [d.id for d in dishes]
    return {
        "request": request,
        "liked_dish_ids": liked_dish_ids(request.user, ids),
        "favorited_dish_ids": favorited_dish_ids(request.user, ids),
    }


class EnvelopeListView(APIView):
    """列表接口的分页 + 信封封装，子类只关心 queryset 与序列化器。"""

    def paginate(self, queryset, request, serializer_class, context=None):
        paginator = EnvelopePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = serializer_class(page, many=True, context=context or {"request": request})
        return paginator.get_paginated_response(serializer.data)


# ---------------------------------------------------------------------------
# 认证：注册 / 登录 / 刷新 / 学号核验
# ---------------------------------------------------------------------------
class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["认证"],
        summary="注册",
        request=RegisterSerializer,
        responses={201: ENVELOPE, 400: FAIL_ENVELOPE},
    )
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = User.objects.create_user(
            username=data["username"].strip(),
            password=data["password"],
            name=(data.get("name") or "").strip(),
            college=(data.get("college") or "").strip(),
            role=User.Role.STUDENT,
        )
        payload = issue_tokens(user)
        payload["user"] = UserProfileSerializer(user).data
        return ok(payload, "注册成功，请完成学号核验", status_code=201)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["认证"],
        summary="登录（账号或学号）",
        request=LoginSerializer,
        responses={200: ENVELOPE, 401: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        account = serializer.validated_data["username"].strip()
        password = serializer.validated_data["password"]

        user = authenticate(request, username=account, password=password)
        if user is None:
            # 也允许直接拿学号当账号登录
            username = (
                User.objects.filter(student_id=account)
                .values_list("username", flat=True)
                .first()
            )
            if username:
                user = authenticate(request, username=username, password=password)
        if user is None:
            raise ApiError(UNAUTHORIZED, "账号或密码不正确", 401)
        if not user.is_active:
            raise ApiError(BANNED, "该账号已被停用，请联系管理员", 403)
        if user.is_banned:
            raise ApiError(BANNED, "该账号已被封禁，无法登录", 403)

        payload = issue_tokens(user)
        payload["user"] = UserProfileSerializer(user).data
        return ok(payload, f"登录成功，欢迎 {user.name or user.username}")


class TokenRefreshView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["认证"],
        summary="刷新 access token",
        request=inline_serializer(
            name="TokenRefreshRequest", fields={"refresh": serializers.CharField()}
        ),
        responses={200: ENVELOPE, 401: FAIL_ENVELOPE},
    )
    def post(self, request):
        refresh_value = str(request.data.get("refresh") or "")
        if not refresh_value:
            raise ApiError(INVALID_DATA, "缺少 refresh 参数")
        serializer = JWTRefreshSerializer(data={"refresh": refresh_value})
        try:
            serializer.is_valid(raise_exception=True)
        except (InvalidToken, TokenError) as exc:
            raise ApiError(UNAUTHORIZED, "登录状态已失效，请重新登录", 401) from exc
        data = serializer.validated_data
        access = data.get("access")
        return ok(
            {"access": access, "token": access, "refresh": data.get("refresh", refresh_value)},
            "令牌已刷新",
        )


class BindStudentView(APIView):
    """学号 + 姓名 + 学院 三重核验。

    数据来源是 ``users`` 表里的学籍记录（``seed`` 生成的 3 条占位账号就是学籍名单）。
    三条必须完全一致才通过；通过后把学号写到当前账号上，占位行删除，
    这样「一个学号只能绑一个账号」由 ``student_id`` 的 unique 约束保证。
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["认证"],
        summary="学号 + 姓名 + 学院 三重核验",
        request=BindStudentSerializer,
        responses={200: ENVELOPE, 400: FAIL_ENVELOPE, 401: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request):
        user = request.user
        if user.is_banned:
            raise ApiError(BANNED, "该账号已被封禁，无法操作")

        serializer = BindStudentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        student_id = serializer.validated_data["student_id"].strip()
        name = serializer.validated_data["name"].strip()
        college = serializer.validated_data["college"].strip()

        if not student_id or not name or not college:
            raise ApiError(INVALID_DATA, "学号、姓名、学院都要填")

        with transaction.atomic():
            if user.student_id and user.student_id != student_id:
                raise ApiError(
                    INVALID_DATA,
                    f"当前账号已绑定学号 {user.student_id}，如需更换请联系管理员",
                )

            roster = (
                User.objects.select_for_update()
                .filter(student_id=student_id, name=name, college=college)
                .first()
            )
            if roster is None:
                raise ApiError(INVALID_DATA, "学号、姓名与学院不匹配，未通过核验")

            if roster.pk == user.pk:
                pass  # 已经是本账号，三重一致，幂等通过
            elif roster.is_roster_placeholder:
                # 学籍占位行：释放学号后由当前账号占用
                roster.delete()
                user.student_id = student_id
                user.name = name
                user.college = college
                user.save(update_fields=["student_id", "name", "college"])
            else:
                raise ApiError(INVALID_DATA, "该学号已被其他账号绑定")

        payload = issue_tokens(user)
        payload["user"] = UserProfileSerializer(user).data
        payload["verified"] = True
        return ok(payload, f"核验通过，欢迎 {user.name}")


# ---------------------------------------------------------------------------
# 菜品：加权随机 / 分页列表
# ---------------------------------------------------------------------------
class RandomDishView(APIView):
    """加权随机推荐。

    权重 = ``RECOMMEND_WEIGHT_BASE``（默认 1）+ 热度 × ``RECOMMEND_WEIGHT_HEAT``（默认 0.06），
    热度 = 点赞 + 收藏，所以热门更容易中，冷门也有机会。
    ``category`` 是**一级标签硬过滤**（每道菜必有一个：美食 / 奶茶 / 甜点）；
    ``tag`` 是**二级标签硬过滤**（微辣 / 偏甜 …，可以没有）。两个都是硬条件：
    抽出来的每一道都必然同时带选中的一级与二级标签。
    ``price_min`` / ``price_max`` 是**价位硬过滤**（两端都含），用来实现
    「只抽 10-20 元」这种预算筛选。
    抽完仍然排除自己最近 ``RECOMMEND_RECENT_LIMIT``（默认 4）条打卡里的菜品，
    但如果这个范围里的菜都吃过了，就退回该范围的完整候选池（依然保证匹配）。
    """

    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["菜品"],
        summary="加权随机抽一道菜",
        description=(
            "权重 = 1 + (likes + favorites) × 0.06；已登录用户排除自己最近 4 条打卡里的菜品。"
            "category（一级标签）、tag（二级标签）与 price_min/price_max（价位，含端点）都是硬过滤。"
            "该来源 / 该组合下没有菜品时返回 404（前端视为「没抽到」）。"
        ),
        parameters=[
            SOURCE_PARAM,
            CATEGORY_PARAM,
            TAG_PARAM,
            PRICE_MIN_PARAM,
            PRICE_MAX_PARAM,
            OpenApiParameter(
                "exclude",
                OpenApiTypes.STR,
                description="额外要避开的菜品 ID，逗号分隔（前端「最近摇到」里用户手动恢复的除外）",
            ),
        ],
        responses={200: ENVELOPE, 400: FAIL_ENVELOPE, 404: FAIL_ENVELOPE},
    )
    def get(self, request):
        source = (request.query_params.get("source") or "all").strip().lower()
        if source not in ALL_SOURCES:
            raise ApiError(
                INVALID_DATA,
                "source 只能是 all / canteen / takeout / restaurant / night / mine",
            )
        if source in PERSONAL_SOURCES and not request.user.is_authenticated:
            raise ApiError(UNAUTHORIZED, "请先登录", 401)
        tags = parse_tags(request)
        category = parse_category(request)
        price_min, price_max = parse_price_range(request)

        queryset = (
            Dish.objects.select_related("shop")
            .filter(shop__status=Shop.Status.OPEN)
            .annotate(comment_count=Count("comments"))
            .prefetch_related("tags")
        )
        personal_checkins: list[Checkin] = []
        if source in PERSONAL_SOURCES:
            # 「想吃·吃过」= 点赞 + 收藏 + 自己打卡/记录里关联过的菜，合成一个候选池
            like_ids = Like.objects.filter(
                user=request.user, target_type=TargetType.DISH
            ).values_list("target_id", flat=True)
            fav_ids = Favorite.objects.filter(
                user=request.user, target_type=TargetType.DISH
            ).values_list("target_id", flat=True)
            eaten_ids = Checkin.objects.filter(
                user=request.user, dish__isnull=False
            ).values_list("dish_id", flat=True)
            # 点赞 / 收藏过的「打卡」也算：打卡关联了菜就用那道菜
            liked_checkin_ids = set(
                Like.objects.filter(
                    user=request.user, target_type=TargetType.CHECKIN
                ).values_list("target_id", flat=True)
            )
            fav_checkin_ids = set(
                Favorite.objects.filter(
                    user=request.user, target_type=TargetType.CHECKIN
                ).values_list("target_id", flat=True)
            )
            checkin_ids = liked_checkin_ids | fav_checkin_ids
            linked_ids = set(
                Checkin.objects.filter(
                    id__in=checkin_ids, dish__isnull=False
                ).values_list("dish_id", flat=True)
            )
            personal_ids = set(like_ids) | set(fav_ids) | set(eaten_ids) | linked_ids

            # 「今天吃了啥」存的是自由填写的菜名，没有关联菜品；
            # 这些打卡（自己的 / 点赞过的 / 收藏过的）按菜名当候选，能对上菜品库的就用菜品
            personal_checkins = list(
                Checkin.objects.select_related("user")
                .filter(Q(user=request.user) | Q(id__in=checkin_ids), dish__isnull=True)
                .order_by("-created_at", "-id")
            )
            names = {
                n
                for n in ((c.dish_name or c.title or "").strip() for c in personal_checkins)
                if n
            }
            if names:
                matched = Dish.objects.filter(
                    shop__status=Shop.Status.OPEN, name__in=names
                ).values_list("id", flat=True)
                personal_ids |= set(matched)
            queryset = queryset.filter(id__in=personal_ids)
        elif source != "all":
            queryset = queryset.filter(shop__type=source)
        # 「想吃·吃过」抽的就是自己点过赞/收藏/记过的全部菜，不再叠标签和价位筛选，
        # 否则用户会看到「明明收藏了很多，却只抽得到一道」
        if source not in PERSONAL_SOURCES:
            # 一级标签：这道菜必须归在选中的类里
            queryset = filter_by_category(queryset, category)
            # 二级标签：多个取交集，一道菜必须同时带这些标签
            for name in tags:
                queryset = queryset.filter(
                    tags__kind__in=[DishTag.Kind.TASTE, DishTag.Kind.TEMP], tags__name=name
                )
            # 价位：两端都含，只传一头就是单边限制
            if price_min is not None:
                queryset = queryset.filter(price__gte=price_min)
            if price_max is not None:
                queryset = queryset.filter(price__lte=price_max)

        pool = list(queryset)

        # 自由填写的打卡菜名不在菜品库（没有档口、价格），当作轻量候选一起抽
        extra_checkins: list[Checkin] = []
        if personal_checkins:
            seen_names = {(d.name or "").strip() for d in pool}
            for c in personal_checkins:
                name = (c.dish_name or c.title or "").strip()
                if not name or name in seen_names:
                    continue
                seen_names.add(name)
                extra_checkins.append(c)

        if not pool and not extra_checkins:
            # 个人来源优先给「怎么才能有」的提示，而不是笼统的没菜
            if source == "mine":
                raise ApiError(
                    NOT_FOUND,
                    "还没有想吃的或吃过的菜，先去点赞、收藏或记一笔",
                    404,
                )
            # 把当前所有条件拼进提示，用户才知道是哪一层卡住了
            conditions = []
            if category:
                conditions.append(category)
            if tags:
                conditions.append("·".join(tags))
            if price_min is not None or price_max is not None:
                conditions.append(format_price_range(price_min, price_max))
            if conditions:
                scope = f"「{'·'.join(conditions)}」"
                has_price = price_min is not None or price_max is not None
                hint = "换个价位或标签试试" if has_price else "换个标签试试"
                raise ApiError(NOT_FOUND, f"{scope}这个组合暂时没有菜，{hint}", 404)
            # 前端把 404 当作「这个来源没菜」，会显示空状态而不是报错
            raise ApiError(NOT_FOUND, "这个来源暂时没有菜品", 404)

        recent_limit = int(getattr(settings, "RECOMMEND_RECENT_LIMIT", 4))
        recent_ids: list[int] = []
        if request.user.is_authenticated and recent_limit > 0:
            recent_ids = list(
                Checkin.objects.filter(user=request.user, dish__isnull=False)
                .order_by("-created_at", "-id")
                .values_list("dish_id", flat=True)[:recent_limit]
            )
        recent_set = set(recent_ids)

        # 前端「最近摇到」列表里没被手动恢复的菜，也一起避开
        raw_exclude = (request.query_params.get("exclude") or "").strip()
        if raw_exclude:
            for piece in raw_exclude.split(","):
                piece = piece.strip()
                if piece.isdigit():
                    recent_set.add(int(piece))

        candidates: list[tuple[str, object]] = [("dish", d) for d in pool] + [
            ("checkin", c) for c in extra_checkins
        ]
        # 最近吃过的菜品避开；全被避开时退回完整候选池
        filtered = [
            item
            for item in candidates
            if not (item[0] == "dish" and item[1].id in recent_set)
        ]
        candidates = filtered or candidates

        base = float(getattr(settings, "RECOMMEND_WEIGHT_BASE", 1.0))
        heat_factor = float(getattr(settings, "RECOMMEND_WEIGHT_HEAT", 0.06))
        weights = [
            max(base + obj.heat * heat_factor, 0.01) if kind == "dish" else base
            for kind, obj in candidates
        ]

        kind, chosen = random.choices(candidates, weights=weights, k=1)[0]
        picked_index = next(i for i, (_, obj) in enumerate(candidates) if obj is chosen)

        if kind == "dish":
            payload = DishSerializer(chosen, context=dish_context(request, [chosen])).data
        else:
            payload = self._checkin_candidate(request, chosen)

        return ok(
            {
                "dish": payload,
                "source": source,
                "category": category,
                "tags": tags,
                "priceRange": {
                    "min": None if price_min is None else float(price_min),
                    "max": None if price_max is None else float(price_max),
                },
                "weight": round(weights[picked_index], 4),
                "poolSize": len(candidates),
                "excludedCount": len(recent_set),
            },
            "",
        )

    @staticmethod
    def _checkin_candidate(request, checkin: Checkin) -> dict:
        """把一条没关联菜品的打卡包装成「菜品」形状返回，前端少改。"""
        image = ""
        if checkin.image:
            try:
                image = request.build_absolute_uri(checkin.image.url)
            except Exception:
                image = ""
        return {
            "id": None,
            "name": (checkin.dish_name or checkin.title or "").strip(),
            "shopId": None,
            "shop": None,
            "image": image,
            "description": checkin.content or "",
            "desc": checkin.content or "",
            "price": None,
            "category": "",
            "emoji": "🍽️",
            "likes": 0,
            "favorites": 0,
            "heat": 0,
            "source": "",
            "sourceLabel": "来自打卡",
            "liked": False,
            "favorited": False,
            "commentCount": 0,
            "categoryTag": "",
            "tags": [],
            "fromCheckin": True,
            "checkinId": checkin.id,
            "checkinWho": checkin.user.username if checkin.user_id else "",
        }


class DishTagListView(APIView):
    """``GET /api/dishes/tags/``：摇一摇标签框的选项来源。

    只返回**有菜**的标签（``dishCount > 0``），避免点了一个必然抽空的标签；
    标签是数据里真实存在的字段，不是从前端的菜名后缀里猜出来的。
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["菜品"],
        summary="可选标签（只列有菜的）",
        parameters=[
            OpenApiParameter("level", OpenApiTypes.INT, description="1 一级标签 / 2 二级标签（默认）"),
            OpenApiParameter("category", OpenApiTypes.STR, description="一级标签，用来限定二级标签的范围"),
        ],
        responses={200: ENVELOPE},
    )
    def get(self, request):
        """``?level=1`` 一级标签；``?level=2&category=美食`` 该一级下的二级标签。"""
        level = (request.query_params.get("level") or "").strip()
        category = parse_category(request)

        tags = DishTag.objects.annotate(
            dish_count=Count(
                "dishes", distinct=True, filter=Q(dishes__shop__status=Shop.Status.OPEN)
            )
        )
        if level == "1":
            tags = tags.filter(kind=DishTag.Kind.CATEGORY)
        else:
            tags = tags.exclude(kind=DishTag.Kind.CATEGORY)
            if category:
                # 只在「这一级分类的菜」上出现过的二级标签：奶茶/甜点这类自然就是空的
                tags = tags.filter(
                    dishes__tags__kind=DishTag.Kind.CATEGORY,
                    dishes__tags__name=category,
                    dishes__shop__status=Shop.Status.OPEN,
                )
        tags = tags.filter(dish_count__gt=0).order_by("sort", "id").distinct()

        items = [
            {
                "name": tag.name,
                "kind": tag.kind,
                "level": 1 if tag.is_category else 2,
                "dishCount": tag.dish_count,
            }
            for tag in tags
        ]
        return ok({"items": items, "total": len(items)})


class DishListView(EnvelopeListView):
    """``GET /api/dishes/``：分页列表，支持 source / shop / category / search。"""

    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["菜品"],
        summary="菜品分页列表",
        parameters=[
            SOURCE_PARAM,
            OpenApiParameter("shop", OpenApiTypes.INT, description="档口 ID"),
            OpenApiParameter("category", OpenApiTypes.STR, description="分类，如 面食"),
            OpenApiParameter("search", OpenApiTypes.STR, description="按菜名 / 简介 / 档口名搜索"),
            OpenApiParameter(
                "ordering",
                OpenApiTypes.STR,
                description="排序：-likes(默认) / likes / -price / price / -favorites / name / id",
            ),
            TAG_PARAM,
            *PAGINATION_PARAMS,
        ],
        responses={200: ENVELOPE},
    )
    def get(self, request):
        queryset = (
            Dish.objects.select_related("shop")
            .filter(shop__status=Shop.Status.OPEN)
            .annotate(comment_count=Count("comments"))
            .prefetch_related("tags")
        )

        source = (request.query_params.get("source") or "").strip().lower()
        if source and source != "all":
            if source not in VALID_SOURCES:
                raise ApiError(INVALID_DATA, "source 取值不合法")
            queryset = queryset.filter(shop__type=source)

        for name in parse_tags(request):
            queryset = queryset.filter(
                tags__kind__in=[DishTag.Kind.TASTE, DishTag.Kind.TEMP], tags__name=name
            ).distinct()

        shop_id = request.query_params.get("shop") or request.query_params.get("shop_id")
        if shop_id:
            queryset = queryset.filter(shop_id=shop_id)

        category = (request.query_params.get("category") or "").strip()
        if category:
            queryset = queryset.filter(category=category)

        keyword = (request.query_params.get("search") or "").strip()
        if keyword:
            queryset = queryset.filter(
                Q(name__icontains=keyword)
                | Q(description__icontains=keyword)
                | Q(shop__name__icontains=keyword)
            )

        ordering = (request.query_params.get("ordering") or "-likes").strip()
        allowed_ordering = {
            "likes", "-likes", "favorites", "-favorites",
            "price", "-price", "id", "-id", "name", "-name",
        }
        if ordering not in allowed_ordering:
            ordering = "-likes"
        queryset = queryset.order_by(ordering, "-id")

        paginator = EnvelopePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = DishSerializer(
            page, many=True, context=dish_context(request, page)
        )
        return paginator.get_paginated_response(serializer.data)


# ---------------------------------------------------------------------------
# 菜品详情 / 评论
# ---------------------------------------------------------------------------
class DishDetailView(APIView):
    """``GET /api/dishes/{id}/``：详情页要的单个菜品，匿名可看。"""

    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["菜品"],
        summary="菜品详情",
        responses={200: ENVELOPE, 404: FAIL_ENVELOPE},
    )
    def get(self, request, pk: int):
        dish = (
            Dish.objects.select_related("shop")
            .annotate(comment_count=Count("comments"))
            .prefetch_related("tags")
            .filter(pk=pk)
            .first()
        )
        if dish is None:
            raise ApiError(NOT_FOUND, "这道菜不存在或已下架", 404)
        return ok(
            {"dish": DishSerializer(dish, context=dish_context(request, [dish])).data}
        )


class DishCommentListCreateView(EnvelopeListView):
    """GET 看评论（免登录）/ POST 发评论（与打卡同规格：已核验 + 未禁言）。

    内容口径：文字最多 100 个字符（按字符算，emoji 算 1 个），图片最多 1 张，
    文字可以为空但「文字和图片不能都没有」。
    """

    authentication_classes = [OptionalJWTAuthentication]

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]
        return [AllowAny()]

    @extend_schema(
        tags=["菜品"],
        summary="菜品评论列表（免登录可看）",
        parameters=PAGINATION_PARAMS,
        responses={200: ENVELOPE, 404: FAIL_ENVELOPE},
    )
    def get(self, request, pk: int):
        if not Dish.objects.filter(pk=pk).exists():
            raise ApiError(NOT_FOUND, "这道菜不存在或已下架", 404)
        queryset = (
            DishComment.objects.select_related("user")
            .filter(dish_id=pk)
            .order_by("-created_at", "-id")
        )
        return self.paginate(queryset, request, DishCommentSerializer)

    @extend_schema(
        tags=["菜品"],
        summary="发表评论（需已核验且未禁言，≤100 字符 + 最多 1 张图）",
        request=DishCommentCreateSerializer,
        responses={
            201: ENVELOPE,
            400: FAIL_ENVELOPE,
            401: FAIL_ENVELOPE,
            403: FAIL_ENVELOPE,
            404: FAIL_ENVELOPE,
        },
    )
    def post(self, request, pk: int):
        user = ensure_can_publish(request.user)

        dish = Dish.objects.filter(pk=pk).first()
        if dish is None:
            raise ApiError(NOT_FOUND, "这道菜不存在或已下架", 404)

        serializer = DishCommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        text = (data.get("text") or "").strip()
        if len(text) > COMMENT_TEXT_MAX:
            raise ApiError(INVALID_DATA, f"评论最多 {COMMENT_TEXT_MAX} 个字符")

        # 与打卡同一套：前端传 data URI / 纯 base64，后端校验真实图片格式后落 MEDIA_ROOT
        image_file = save_base64_image(request.data.get("image"), name_hint="comment")
        if not text and image_file is None:
            raise ApiError(INVALID_DATA, "写点什么，或者配一张图")

        comment = DishComment(user=user, dish=dish, text=text)
        if image_file is not None:
            comment.image = image_file
        comment.save()

        return ok(
            {
                "comment": DishCommentSerializer(
                    comment, context={"request": request}
                ).data,
                "total": dish.comments.count(),
            },
            "评论成功",
            status_code=201,
        )


# ---------------------------------------------------------------------------
# 打卡
# ---------------------------------------------------------------------------
class CheckinDetailView(APIView):
    """删除自己发的打卡。别人的打卡不能删（管理员走 /admin/）。"""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["打卡"],
        summary="删除打卡（只能删自己的）",
        responses={200: ENVELOPE, 401: FAIL_ENVELOPE, 403: FAIL_ENVELOPE, 404: FAIL_ENVELOPE},
    )
    def delete(self, request, pk: int):
        user = ensure_authenticated(request.user)
        checkin = Checkin.objects.filter(pk=pk).first()
        if checkin is None:
            raise ApiError(NOT_FOUND, "打卡不存在或已被删除")
        if checkin.user_id != user.id and not user.is_staff:
            raise ApiError(FORBIDDEN, "只能删除自己的打卡")

        # 连带清掉这条打卡上的点赞 / 收藏 / 举报，避免留下孤儿数据
        Checkin.objects.filter(pk=checkin.pk).delete()
        Like.objects.filter(target_type=TargetType.CHECKIN, target_id=pk).delete()
        Favorite.objects.filter(target_type=TargetType.CHECKIN, target_id=pk).delete()
        Report.objects.filter(target_type=TargetType.CHECKIN, target_id=pk).delete()

        return ok({"id": pk}, "打卡已删除")


class CheckinListCreateView(EnvelopeListView):
    """GET 打卡广场（匿名可看）/ POST 发布打卡（需已核验且未禁言）。"""

    authentication_classes = [OptionalJWTAuthentication]

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]
        return [AllowAny()]

    @extend_schema(
        tags=["打卡"],
        summary="打卡广场（匿名可看）",
        parameters=[
            OpenApiParameter("mine", OpenApiTypes.BOOL, description="true 只看自己的"),
            OpenApiParameter("dish", OpenApiTypes.INT, description="按菜品 ID 过滤"),
            OpenApiParameter("search", OpenApiTypes.STR, description="按内容搜索"),
            OpenApiParameter("liked", OpenApiTypes.BOOL, description="true 只看我点赞过的"),
            OpenApiParameter("favorited", OpenApiTypes.BOOL, description="true 只看我收藏的"),
            *PAGINATION_PARAMS,
        ],
        responses={200: ENVELOPE, 401: FAIL_ENVELOPE},
    )
    def get(self, request):
        queryset = Checkin.objects.select_related("user", "dish", "dish__shop").order_by(
            "-created_at", "-id"
        )

        mine = (request.query_params.get("mine") or "").lower()
        scope = (request.query_params.get("scope") or "").lower()
        looking_mine = mine in {"1", "true", "yes"} or scope == "mine"

        # 「我点赞过的」「我收藏的」：先取 id 集合，再决定可见范围
        liked_ids = None
        favorited_ids = None
        for flag, model, attr in (
            ("liked", Like, "liked_ids"),
            ("favorited", Favorite, "favorited_ids"),
        ):
            if (request.query_params.get(flag) or "").lower() in {"1", "true", "yes"}:
                if not request.user.is_authenticated:
                    raise ApiError(UNAUTHORIZED, "请先登录", 401)
                ids = list(
                    model.objects.filter(
                        user=request.user, target_type=TargetType.CHECKIN
                    ).values_list("target_id", flat=True)
                )
                if attr == "liked_ids":
                    liked_ids = ids
                else:
                    favorited_ids = ids

        if looking_mine:
            # 个人板块：看自己的全部记录，含 private
            if not request.user.is_authenticated:
                raise ApiError(UNAUTHORIZED, "请先登录", 401)
            queryset = queryset.filter(user=request.user)
        elif liked_ids is not None or favorited_ids is not None:
            # 「我赞过 / 我收藏」里自己发的私密记录也该看得到
            queryset = queryset.filter(
                Q(visibility=Checkin.Visibility.PUBLIC) | Q(user=request.user)
            )
        else:
            # 社区板块：只看公开的；私密打卡不进广场，也不可被举报
            queryset = queryset.filter(visibility=Checkin.Visibility.PUBLIC)

        if liked_ids is not None:
            queryset = queryset.filter(id__in=liked_ids)
        if favorited_ids is not None:
            queryset = queryset.filter(id__in=favorited_ids)

        dish_id = request.query_params.get("dish") or request.query_params.get("dish_id")
        if dish_id:
            queryset = queryset.filter(dish_id=dish_id)

        keyword = (request.query_params.get("search") or "").strip()
        if keyword:
            queryset = queryset.filter(content__icontains=keyword)

        paginator = EnvelopePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        ids = [item.id for item in page]
        context = {"request": request}
        if request.user.is_authenticated and ids:
            context["liked_checkin_ids"] = set(
                Like.objects.filter(
                    user=request.user, target_type=TargetType.CHECKIN, target_id__in=ids
                ).values_list("target_id", flat=True)
            )
            context["favorited_checkin_ids"] = set(
                Favorite.objects.filter(
                    user=request.user, target_type=TargetType.CHECKIN, target_id__in=ids
                ).values_list("target_id", flat=True)
            )
        serializer = CheckinSerializer(page, many=True, context=context)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        tags=["打卡"],
        summary="发布打卡（需已核验且未禁言）",
        request=CheckinCreateSerializer,
        responses={201: ENVELOPE, 400: FAIL_ENVELOPE, 401: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request):
        user = request.user
        # 私密记录：登录即可；发到社区：还要完成学号核验
        ensure_can_record_private(user)

        serializer = CheckinCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if (data.get("visibility") or Checkin.Visibility.PUBLIC) == Checkin.Visibility.PUBLIC:
            ensure_verified(user)

        title = (data.get("title") or "").strip()[:64]
        content = (data.get("content") or "").strip()
        dish_name = (data.get("dish_name") or "").strip()[:64]
        # 标题 / 描述 / 菜名 任意一个都行；标题为空时用菜名兜底当标题
        if not title and not content and not dish_name:
            raise ApiError(INVALID_DATA, "标题和描述至少写一个吧")
        if len(content) > 500:
            raise ApiError(INVALID_DATA, "打卡内容最多 500 字")

        dish = self._resolve_dish(data)

        image_file = save_base64_image(request.data.get("image"), name_hint="checkin")

        checkin = Checkin(
            user=user,
            title=title or dish_name,
            content=content,
            dish=dish,
            dish_name=dish_name,
            visibility=data.get("visibility") or Checkin.Visibility.PUBLIC,
        )
        if image_file is not None:
            checkin.image = image_file
        checkin.save()

        serializer = CheckinSerializer(
            checkin, context={"request": request, "liked_checkin_ids": set()}
        )
        return ok(
            {
                "checkin": serializer.data,
                "id": checkin.id,
                "at": int(checkin.created_at.timestamp() * 1000),
            },
            "打卡成功",
            status_code=201,
        )

    @staticmethod
    def _resolve_dish(data: dict) -> Dish | None:
        """支持 dish_id / dish（ID）与 dish_name（按名字匹配已有菜品）。"""
        dish_id = data.get("dish_id") or data.get("dish")
        if dish_id:
            dish = Dish.objects.filter(pk=dish_id).first()
            if dish is None:
                raise ApiError(INVALID_DATA, "关联的菜品不存在")
            return dish
        dish_name = (data.get("dish_name") or "").strip()
        if dish_name:
            return Dish.objects.filter(name=dish_name).first()
        return None


# ---------------------------------------------------------------------------
# 点赞 / 收藏
# ---------------------------------------------------------------------------
class ToggleLikeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["互动"],
        summary="点赞 / 取消点赞",
        description="同一目标点一次是点赞，再点一次是取消；菜品会同步维护 likes 计数。",
        request=ToggleTargetSerializer,
        responses={200: ENVELOPE, 400: FAIL_ENVELOPE, 401: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request):
        user = ensure_authenticated(request.user)
        if user.is_banned:
            raise ApiError(BANNED, "该账号已被封禁，无法操作")

        serializer = ToggleTargetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_type = serializer.validated_data["target_type"]
        target_id = serializer.validated_data["target_id"]
        resolve_target(target_type, target_id)

        with transaction.atomic():
            like = Like.objects.filter(
                user=user, target_type=target_type, target_id=target_id
            ).first()
            liked = like is None
            if like is not None:
                like.delete()
            else:
                try:
                    Like.objects.create(
                        user=user, target_type=target_type, target_id=target_id
                    )
                except IntegrityError as exc:  # 唯一约束兜底并发双击
                    raise ApiError(INVALID_DATA, "操作太频繁，请稍后重试") from exc

            likes_count = None
            if target_type == TargetType.DISH:
                Dish.objects.filter(pk=target_id).update(
                    likes=Greatest(F("likes") + Value(1 if liked else -1), Value(0))
                )
                likes_count = (
                    Dish.objects.filter(pk=target_id).values_list("likes", flat=True).first()
                )
            else:
                # 打卡等目标没有计数列，实时数一下；前端就不用自己加减
                likes_count = Like.objects.filter(
                    target_type=target_type, target_id=target_id
                ).count()

        return ok(
            {
                "target_type": target_type,
                "target_id": target_id,
                "liked": liked,
                "likes": likes_count,
            },
            "点赞成功" if liked else "已取消点赞",
        )


class ToggleFavoriteView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["互动"],
        summary="收藏 / 取消收藏",
        request=ToggleTargetSerializer,
        responses={200: ENVELOPE, 400: FAIL_ENVELOPE, 401: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request):
        user = ensure_authenticated(request.user)
        if user.is_banned:
            raise ApiError(BANNED, "该账号已被封禁，无法操作")

        serializer = ToggleTargetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_type = serializer.validated_data["target_type"]
        target_id = serializer.validated_data["target_id"]
        resolve_target(target_type, target_id)

        with transaction.atomic():
            favorite = Favorite.objects.filter(
                user=user, target_type=target_type, target_id=target_id
            ).first()
            favorited = favorite is None
            if favorite is not None:
                favorite.delete()
            else:
                try:
                    Favorite.objects.create(
                        user=user, target_type=target_type, target_id=target_id
                    )
                except IntegrityError as exc:
                    raise ApiError(INVALID_DATA, "操作太频繁，请稍后重试") from exc

            favorites_count = None
            if target_type == TargetType.DISH:
                Dish.objects.filter(pk=target_id).update(
                    favorites=Greatest(
                        F("favorites") + Value(1 if favorited else -1), Value(0)
                    )
                )
                favorites_count = (
                    Dish.objects.filter(pk=target_id)
                    .values_list("favorites", flat=True)
                    .first()
                )
            else:
                favorites_count = Favorite.objects.filter(
                    target_type=target_type, target_id=target_id
                ).count()

        return ok(
            {
                "target_type": target_type,
                "target_id": target_id,
                "favorited": favorited,
                "favorites": favorites_count,
            },
            "收藏成功" if favorited else "已取消收藏",
        )


class FavoriteListView(EnvelopeListView):
    """我的收藏：菜品类收藏直接展开成菜品对象（前端按菜品列表渲染）。"""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["互动"],
        summary="我的收藏",
        description="菜品类收藏会把菜品对象展开到 items 里，前端可直接按菜品列表渲染。",
        parameters=[
            OpenApiParameter(
                "target_type",
                OpenApiTypes.STR,
                description="按对象类型过滤：dish / shop / checkin / user",
            ),
            *PAGINATION_PARAMS,
        ],
        responses={200: ENVELOPE, 401: FAIL_ENVELOPE},
    )
    def get(self, request):
        queryset = Favorite.objects.filter(user=request.user).order_by("-created_at", "-id")
        # 默认只给「菜品收藏」——「我的收藏」那一栏是按菜品卡片渲染的，
        # 混进打卡会出现没有名字的空卡片。要看打卡收藏显式传 target_type=checkin。
        target_type = (request.query_params.get("target_type") or "dish").strip()
        if target_type in TargetType.values:
            queryset = queryset.filter(target_type=target_type)

        paginator = EnvelopePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)

        dish_ids = [
            fav.target_id for fav in page if fav.target_type == TargetType.DISH
        ]
        dishes = list(
            Dish.objects.select_related("shop")
            .filter(id__in=dish_ids)
            .annotate(comment_count=Count("comments"))
            .prefetch_related("tags")
        )
        dish_map = {
            dish.id: DishSerializer(dish, context=dish_context(request, dishes)).data
            for dish in dishes
        }

        items = []
        for fav in page:
            favorited_at = int(fav.created_at.timestamp() * 1000)
            if fav.target_type == TargetType.DISH:
                dish_data = dish_map.get(fav.target_id)
                if dish_data:
                    items.append(
                        {
                            **dish_data,
                            "target_type": fav.target_type,
                            "target_id": fav.target_id,
                            "favorite_id": fav.id,
                            "favoritedAt": favorited_at,
                        }
                    )
                    continue
            if fav.target_type == TargetType.CHECKIN:
                checkin = (
                    Checkin.objects.select_related("user", "dish")
                    .filter(pk=fav.target_id)
                    .first()
                )
                if checkin is not None:
                    items.append(
                        {
                            "target_type": fav.target_type,
                            "target_id": fav.target_id,
                            "favorite_id": fav.id,
                            "favoritedAt": favorited_at,
                            "id": checkin.id,
                            "name": checkin.dish.name if checkin.dish_id else "打卡",
                            "content": checkin.content,
                            "who": checkin.user.name or checkin.user.username,
                            "image": (
                                request.build_absolute_uri(checkin.image.url)
                                if checkin.image
                                else ""
                            ),
                            "dish": None,
                        }
                    )
                    continue

            items.append(
                {
                    "target_type": fav.target_type,
                    "target_id": fav.target_id,
                    "favorite_id": fav.id,
                    "favoritedAt": favorited_at,
                    "dish": None,
                }
            )

        return paginator.get_paginated_response(items)


# ---------------------------------------------------------------------------
# 举报
# ---------------------------------------------------------------------------
class ReportCreateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["举报"],
        summary="举报内容 / 用户",
        description="同一人对同一条内容只能有一条待审核举报；累计到阈值会自动禁言被举报人。",
        request=ReportCreateSerializer,
        responses={201: ENVELOPE, 400: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request):
        user = ensure_verified(request.user)

        serializer = ReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if data["reported_id"] == user.id:
            raise ApiError(INVALID_DATA, "不能举报自己")
        reported = User.objects.filter(pk=data["reported_id"]).first()
        if reported is None:
            raise ApiError(INVALID_DATA, "被举报的用户不存在")
        resolve_target(data["target_type"], data["target_id"])

        duplicated = Report.objects.filter(
            reporter=user,
            reported=reported,
            target_type=data["target_type"],
            target_id=data["target_id"],
            status=Report.Status.PENDING,
        ).exists()
        if duplicated:
            raise ApiError(INVALID_DATA, "你已经举报过这条内容，正在处理中")

        auto_muted = False
        with transaction.atomic():
            report = Report.objects.create(
                reporter=user,
                reported=reported,
                target_type=data["target_type"],
                target_id=data["target_id"],
                reason=data["reason"],
            )
            User.objects.filter(pk=reported.pk).update(report_count=F("report_count") + 1)
            reported.refresh_from_db(fields=["report_count", "status", "ban_until"])

            threshold = int(getattr(settings, "AUTO_MUTE_REPORT_COUNT", 0))
            if threshold and reported.report_count >= threshold and not reported.is_banned:
                reported.status = User.Status.MUTED
                reported.ban_until = timezone.now() + timedelta(
                    hours=int(getattr(settings, "AUTO_MUTE_HOURS", 24))
                )
                reported.save(update_fields=["status", "ban_until"])
                auto_muted = True

        return ok(
            {
                "report": ReportSerializer(report).data,
                "reportCount": reported.report_count,
                "autoMuted": auto_muted,
            },
            "举报已提交，等待审核",
            status_code=201,
        )


# ---------------------------------------------------------------------------
# 投票
# ---------------------------------------------------------------------------
class VoteListCreateView(EnvelopeListView):
    """GET 列表（匿名可看）/ POST 发起投票（需已核验且未禁言）。"""

    authentication_classes = [OptionalJWTAuthentication]

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]
        return [AllowAny()]

    @extend_schema(
        tags=["投票"],
        summary="投票列表（匿名可看）",
        parameters=[
            OpenApiParameter(
                "status",
                OpenApiTypes.STR,
                description="过滤状态：ongoing / passed / rejected / expired",
            ),
            OpenApiParameter("mine", OpenApiTypes.BOOL, description="true 只看自己发起的"),
            *PAGINATION_PARAMS,
        ],
        responses={200: ENVELOPE, 401: FAIL_ENVELOPE},
    )
    def get(self, request):
        # 惰性结算：过期但还挂着 ongoing 的投票顺手标记，列表里状态才准
        Vote.objects.filter(
            status=Vote.Status.ONGOING, deadline__lte=timezone.now()
        ).update(status=Vote.Status.EXPIRED)

        queryset = Vote.objects.select_related("creator").order_by("-created_at", "-id")
        status_value = (request.query_params.get("status") or "").strip()
        if status_value in Vote.Status.values:
            queryset = queryset.filter(status=status_value)
        mine = (request.query_params.get("mine") or "").lower()
        if mine in {"1", "true", "yes"}:
            if not request.user.is_authenticated:
                raise ApiError(UNAUTHORIZED, "请先登录", 401)
            queryset = queryset.filter(creator=request.user)

        paginator = EnvelopePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)

        my_options: dict[int, str] = {}
        if request.user.is_authenticated and page:
            my_options = dict(
                VoteRecord.objects.filter(
                    user=request.user, vote_id__in=[v.id for v in page]
                ).values_list("vote_id", "option")
            )
        serializer = VoteSerializer(
            page,
            many=True,
            context={
                "request": request,
                "my_options": my_options,
                # 这一页里哪些投票已经被复审过了，前端据此隐藏「申请复审」
                "reviewed_ids": set(
                    Vote.objects.filter(review_of__in=[v.id for v in page]).values_list(
                        "review_of_id", flat=True
                    )
                )
                if page
                else set(),
            },
        )
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        tags=["投票"],
        summary="发起投票（需已核验且未禁言）",
        request=VoteCreateSerializer,
        responses={201: ENVELOPE, 400: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request):
        user = ensure_can_publish(request.user)

        serializer = VoteCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        title = data["title"].strip()
        if not title:
            raise ApiError(INVALID_DATA, "给投票起个标题")
        target = (data.get("target") or "").strip()

        deadline = timezone.now() + timedelta(
            hours=int(getattr(settings, "VOTE_DEFAULT_HOURS", 12))
        )
        vote = Vote.objects.create(
            creator=user,
            title=title,
            target=target,
            target_count=data["target_count"],
            deadline=deadline,
            status=Vote.Status.ONGOING,
        )
        return ok(
            {
                "vote": VoteSerializer(vote, context={"request": request}).data,
                "need": vote.need,
            },
            "投票已创建",
            status_code=201,
        )


class CastVoteView(APIView):
    """投票：事务 + ``(vote, user)`` 唯一约束防刷，过半立即结算。

    竞态处理：先做一次廉价预检（已投 / 已结束）避免无谓加锁，
    进事务后再 ``select_for_update`` 重新校验一次；真正兜底的是唯一约束，
    并发双击时 ``IntegrityError`` 同样翻译成 ``ALREADY_VOTED``。
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["投票"],
        summary="投票（agree / disagree）",
        description=(
            "need = floor(target_count / 2) + 1；agree >= need → passed，"
            "disagree >= need → rejected，已结算后返回 409 VOTE_CLOSED。"
        ),
        request=VoteCastSerializer,
        responses={200: ENVELOPE, 404: FAIL_ENVELOPE, 409: FAIL_ENVELOPE, 403: FAIL_ENVELOPE},
    )
    def post(self, request, pk: int):
        user = ensure_can_publish(request.user)

        serializer = VoteCastSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        option = serializer.validated_data["option"]

        vote = Vote.objects.filter(pk=pk).first()
        if vote is None:
            raise ApiError(NOT_FOUND, "投票不存在", 404)
        if vote.status != Vote.Status.ONGOING:
            raise ApiError(VOTE_CLOSED, "投票已结束，不能再投")
        if vote.deadline <= timezone.now():
            Vote.objects.filter(pk=vote.pk, status=Vote.Status.ONGOING).update(
                status=Vote.Status.EXPIRED
            )
            raise ApiError(VOTE_CLOSED, "投票已截止，不能再投")
        if VoteRecord.objects.filter(vote_id=vote.pk, user=user).exists():
            raise ApiError(ALREADY_VOTED)

        try:
            with transaction.atomic():
                locked = Vote.objects.select_for_update().filter(pk=pk).first()
                if locked is None:
                    raise ApiError(NOT_FOUND, "投票不存在", 404)
                if locked.status != Vote.Status.ONGOING:
                    raise ApiError(VOTE_CLOSED, "投票已结束，不能再投")
                if locked.deadline <= timezone.now():
                    raise ApiError(VOTE_CLOSED, "投票已截止，不能再投")
                if VoteRecord.objects.filter(vote=locked, user=user).exists():
                    raise ApiError(ALREADY_VOTED)

                VoteRecord.objects.create(vote=locked, user=user, option=option)

                if option == VoteRecord.Option.AGREE:
                    locked.agree_count = F("agree_count") + 1
                else:
                    locked.disagree_count = F("disagree_count") + 1
                locked.save(update_fields=["agree_count", "disagree_count"])
                locked.refresh_from_db()

                # 过半判定：agree >= need → passed；disagree >= need → rejected
                locked.settle(save=True)
        except IntegrityError as exc:
            raise ApiError(ALREADY_VOTED) from exc

        return ok(
            {
                "vote": VoteSerializer(
                    locked, context={"request": request, "my_options": {locked.id: option}}
                ).data,
                "my_option": option,
            },
            "投票成功",
        )


class ReviewVoteView(APIView):
    """申请复审：对已出结果的投票，扩大目标人数重新投一次。

    规则（对应文档 3.7 的「申请复审」）：
    - 只有参与过该投票的人、或发起人本人可以申请
    - 原投票必须已经出结果（通过 / 未通过 / 已截止）
    - 一次投票只能复审一次；复审投票本身不能再被复审
    - 复审的目标人数放大到 1.5 倍（至少 +2，封顶 VOTE_TARGET_COUNT_MAX）
    - 最终以复审结果为准（列表按时间倒序，复审天然排在前面）
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["投票"],
        summary="申请复审（扩大参与人数重新投票）",
        description=(
            "参与者或发起人可对已结算的投票申请复审；"
            "新投票的 target_count 为原来的 1.5 倍（至少 +2）。"
        ),
        responses={201: ENVELOPE, 400: FAIL_ENVELOPE, 403: FAIL_ENVELOPE, 404: FAIL_ENVELOPE},
    )
    def post(self, request, pk: int):
        user = ensure_can_publish(request.user)

        with transaction.atomic():
            original = Vote.objects.select_for_update().filter(pk=pk).first()
            if original is None:
                raise ApiError(NOT_FOUND, "投票不存在", 404)

            if original.is_review:
                raise ApiError(INVALID_DATA, "复审投票不能再申请复审")

            if original.status == Vote.Status.ONGOING:
                raise ApiError(INVALID_DATA, "投票还在进行中，等出结果后再申请复审")

            if Vote.objects.filter(review_of=original).exists():
                raise ApiError(INVALID_DATA, "这个投票已经复审过了")

            participated = VoteRecord.objects.filter(vote=original, user=user).exists()
            if not participated and original.creator_id != user.id:
                raise ApiError(FORBIDDEN, "只有参与过这次投票的人才能申请复审")

            max_count = int(getattr(settings, "VOTE_TARGET_COUNT_MAX", 99))
            expanded = original.target_count + max(2, original.target_count // 2)
            new_count = min(max_count, expanded)

            deadline = timezone.now() + timedelta(
                hours=int(getattr(settings, "VOTE_DEFAULT_HOURS", 12))
            )
            review = Vote.objects.create(
                creator=user,
                title=f"复审：{original.title}"[:100],
                target=original.target,
                target_count=new_count,
                deadline=deadline,
                status=Vote.Status.ONGOING,
                review_of=original,
            )

        return ok(
            {
                "vote": VoteSerializer(review, context={"request": request}).data,
                "need": review.need,
                "originalId": original.id,
                "targetCount": new_count,
            },
            f"已发起复审，参与人数扩大到 {new_count} 人",
            status_code=201,
        )

# ---------------------------------------------------------------------------
# 个人板块：今天吃了啥（图片识别） + 个人偏好画像
# ---------------------------------------------------------------------------
class RecognizeView(APIView):
    """POST /api/recognize/ —— 把打卡图片交给视觉模型，返回菜品候选。

    没配 ``LLM_API_KEY`` 时返回 ``ready: false``，前端降级成手动选菜，
    不报错、不阻断打卡流程。
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["个人"],
        summary="识别图片里的菜品",
        description="入参 image 为 data URI 或纯 base64；返回最多 3 个候选菜名。",
        responses={200: ENVELOPE, 400: FAIL_ENVELOPE, 401: FAIL_ENVELOPE},
    )
    def post(self, request):
        image = (request.data.get("image") or "").strip()
        if not image:
            raise ApiError(INVALID_DATA, "没有收到图片")
        if len(image) > 7_000_000:
            raise ApiError(INVALID_DATA, "图片太大了，压缩后再试")

        if not provider_ready():
            return ok(
                {"dishes": [], "note": "未配置视觉模型，请手动选择菜品", "ready": False},
                "识别服务未启用",
            )

        try:
            result = recognize(image)
        except VisionError as exc:
            return ok(
                {"dishes": [], "note": str(exc)[:120], "ready": True},
                "识别失败，可以手动填写",
            )

        return ok({**result, "ready": True}, "识别完成")


class PreferencesView(APIView):
    """GET /api/preferences/ —— 从我的打卡里算个人偏好画像。

    私密打卡**也算**：不进社区，但一样用来形成个人口味偏好。
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["个人"],
        summary="个人饮食偏好（来自全部打卡，含私密）",
        responses={200: ENVELOPE, 401: FAIL_ENVELOPE},
    )
    def get(self, request):
        from collections import Counter
        from datetime import timedelta

        from django.utils import timezone

        qs = (
            Checkin.objects.filter(user=request.user)
            .select_related("dish", "dish__shop")
            .order_by("-created_at")
        )
        items = list(qs[:100])

        names = Counter()
        categories = Counter()
        sources = Counter()
        for c in items:
            # 名字优先级：关联菜品 → 填的菜名 → 标题
            # 只写了标题的打卡（比如在打卡广场手写的）也要算进「常吃」
            name = ""
            if c.dish_id:
                name = c.dish.name
            name = name or (c.dish_name or "").strip() or (c.title or "").strip()
            if name:
                names[name] += 1
            if c.dish_id and c.dish.category:
                categories[c.dish.category] += 1
            if c.dish_id and c.dish.shop_id:
                sources[c.dish.shop.get_type_display()] += 1

        week_ago = timezone.now() - timedelta(days=7)
        last7 = [c for c in items if c.created_at >= week_ago]

        return ok(
            {
                "totalCheckins": len(items),
                "last7Days": len(last7),
                "privateCount": sum(
                    1 for c in items if c.visibility == Checkin.Visibility.PRIVATE
                ),
                "topDishes": [{"name": n, "count": c} for n, c in names.most_common(5)],
                "topCategories": [
                    {"name": n, "count": c} for n, c in categories.most_common(5)
                ],
                "topSources": [{"name": n, "count": c} for n, c in sources.most_common(5)],
            }
        )


class MediaView(APIView):
    """返回数据库里存的图片（``MEDIA_URL = /api/media/``）。

    图片不是敏感资源，这里不要求登录；路径里的文件名带 uuid，猜不到。
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = []

    @extend_schema(
        summary="读取上传的图片",
        description="打卡 / 菜品图片存在数据库里，由这个接口吐出来。公开可读。",
        responses={(200, "image/*"): OpenApiTypes.BINARY},
        auth=[],
    )
    def get(self, request, name: str):
        blob = MediaBlob.objects.filter(name=name).first()
        if blob is None:
            raise ApiError(NOT_FOUND, "图片不存在")
        response = HttpResponse(bytes(blob.data), content_type=blob.content_type)
        # 文件名带 uuid，内容不会变，可以长期缓存
        response["Cache-Control"] = "public, max-age=31536000, immutable"
        response["Content-Length"] = str(blob.size or len(blob.data))
        return response


class HealthView(APIView):
    """GET /api/health/ —— 存活 + 数据库连通性探针（Render 健康检查用）。

    不查业务表，只做 ``SELECT 1``：数据库刚建好、还没 migrate 时返回 503，
    前端与监控都能立刻看出来是「库没通」而不是「服务没起来」。
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["运维"],
        summary="健康检查（含数据库连通性）",
        responses={200: ENVELOPE, 503: FAIL_ENVELOPE},
    )
    def get(self, request):
        from django.db import connection

        db_ok, db_error = True, ""
        try:
            with connection.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        except Exception as exc:  # noqa: BLE001 - 探针要吞掉一切异常并如实上报
            db_ok, db_error = False, f"{type(exc).__name__}: {exc}"

        if not db_ok:
            return Response(
                {
                    "ok": False,
                    "code": "DB_UNAVAILABLE",
                    "message": "数据库连接失败",
                    "data": {"service": "what2eat-api", "database": "down", "detail": db_error},
                },
                status=503,
            )

        return ok(
            {
                "service": "what2eat-api",
                "database": "up",
                "dishes": Dish.objects.count(),
                "shops": Shop.objects.count(),
                # 学籍条数：为 0 说明 import_students 没跑过，线上任何真实学号都核验不过
                "students": User.objects.filter(username__startswith="roster_").count(),
            },
            "ok",
        )
