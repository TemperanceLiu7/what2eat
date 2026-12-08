"""``python manage.py seed`` —— 导入演示菜品数据。

内容来自一份人工整理的菜品清单（19 道菜 / 18 个档口，全部是外卖与食堂）：

- 一手来源：``docs`` 之外的原始清单（Word），每道菜配一张实拍/官方图；
- 图片放在 ``core/seed_media/dishes/``，执行时复制进 ``MEDIA_ROOT/dishes/``，
  再把相对路径写进 ``Dish.image``，所以 clone 下来跑一次 seed 就有图；
- 学籍不在这里导入：真实名单由 ``import_students`` 从 ``data/students.csv`` 导入。

标签是菜品自己的字段，不写在菜名里：一级标签（美食/奶茶/甜点）每道菜恰好一个，
二级标签（微辣/偏辣/热乎的…）可以没有；奶茶、甜点不带二级标签。

用法::

    python manage.py seed                # 幂等导入：已有的按清单更新，不删别的菜
    python manage.py seed --wipe         # 先清空全部菜品与档口，再按清单重建
    python manage.py seed --admin        # 额外建一个后台账号 admin / admin123456

``--wipe`` 会把 ``dishes`` / ``shops`` 两张表清空重来（打卡记录里的菜名会保留，
只是不再关联到具体菜品），适合「这个库的菜品全部由清单托管」的用法。
"""
from __future__ import annotations

import os
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import (
    Dish,
    DishTag,
    Favorite,
    Like,
    MediaBlob,
    Report,
    Shop,
    TargetType,
    User,
)

# 标签表：name / kind / sort
# 一级（category）：美食 / 奶茶 / 甜点 —— 每道菜必须有一个；摇一摇先选它
# 二级（taste / temp）：微辣 / 偏辣 / 偏甜 / 热乎的 —— 可以没有；只有选「美食」才出现
TAGS: list[dict] = [
    {"name": "美食", "kind": DishTag.Kind.CATEGORY, "sort": 1},
    {"name": "奶茶", "kind": DishTag.Kind.CATEGORY, "sort": 2},
    {"name": "甜点", "kind": DishTag.Kind.CATEGORY, "sort": 3},
    {"name": "微辣", "kind": DishTag.Kind.TASTE, "sort": 110},
    {"name": "偏辣", "kind": DishTag.Kind.TASTE, "sort": 115},
    {"name": "中辣", "kind": DishTag.Kind.TASTE, "sort": 120},
    {"name": "特辣", "kind": DishTag.Kind.TASTE, "sort": 130},
    {"name": "偏咸", "kind": DishTag.Kind.TASTE, "sort": 140},
    {"name": "偏甜", "kind": DishTag.Kind.TASTE, "sort": 150},
    {"name": "偏酸", "kind": DishTag.Kind.TASTE, "sort": 160},
    {"name": "清淡", "kind": DishTag.Kind.TASTE, "sort": 170},
    {"name": "热乎的", "kind": DishTag.Kind.TEMP, "sort": 180},
    {"name": "凉的", "kind": DishTag.Kind.TEMP, "sort": 190},
]

# name / type / location
# 外卖店的 location 就写「外卖」：清单里没有门店地址，不编造具体位置
SHOPS: list[dict] = [
    {"name": "茶百道", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "古茗", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "蜜雪冰城", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "MStand", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "李山山茶事", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "牧场酸奶鲜榨果汁（二食堂店）", "type": Shop.Type.CANTEEN, "location": "二食堂"},
    {"name": "王春春鸡汤饭", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "德发记", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "杨国福麻辣烫", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "米仓食堂", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "chuachua卤肉饭", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "百年神厨（川大店）", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "BerBer希腊酸奶（玉林店）", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "满记甜品", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "和熟 · 巴斯克芝士蛋糕", "type": Shop.Type.TAKEOUT, "location": "外卖"},
    {"name": "望江东1食堂岳池米粉", "type": Shop.Type.CANTEEN, "location": "望江东区 1 食堂"},
    {"name": "望江活动中心食堂", "type": Shop.Type.CANTEEN, "location": "望江活动中心"},
]

# shop 写档口名（不用下标，免得增删档口后错位）；group 是一级标签（缺省=美食）；tags 只放二级标签
# image 是 ``core/seed_media/dishes/`` 下的文件名；清单里没配图的菜就留空
# 清单只给了「菜名 / 档口 / 价格 / 标签」，简介与点赞收藏没有来源，留空 / 记 0
DISHES: list[dict] = [
    # ---- 奶茶（7 道，只带一级标签） ----
    {"shop": "茶百道", "name": "杨枝甘露", "price": "19.00", "category": "饮品",
     "group": "奶茶", "tags": [], "image": "01.jpg"},
    {"shop": "茶百道", "name": "青提茉莉", "price": "17.00", "category": "饮品",
     "group": "奶茶", "tags": [], "image": "02.jpg"},
    {"shop": "古茗", "name": "桂花酒酿小丸", "price": "17.00", "category": "饮品",
     "group": "奶茶", "tags": [], "image": "03.jpg"},
    {"shop": "蜜雪冰城", "name": "珍珠奶茶", "price": "7.80", "category": "饮品",
     "group": "奶茶", "tags": [], "image": "05.jpg"},
    {"shop": "MStand", "name": "焦糖蛋挞拿铁", "price": "38.00", "category": "咖啡",
     "group": "奶茶", "tags": [], "image": "06.jpg"},
    {"shop": "李山山茶事", "name": "一抹红豆香", "price": "22.00", "category": "饮品",
     "group": "奶茶", "tags": [], "image": "07.jpg"},
    {"shop": "牧场酸奶鲜榨果汁（二食堂店）", "name": "牛油果蓝莓酸奶", "price": "20.00", "category": "酸奶",
     "group": "奶茶", "tags": [], "image": "08.jpg"},
    # ---- 美食（8 道） ----
    {"shop": "王春春鸡汤饭", "name": "姬松茸鸡汤饭", "price": "27.90", "category": "汤饭",
     "tags": ["热乎的"], "image": "09.jpg"},
    {"shop": "德发记", "name": "蛹虫草乌鸡汤", "price": "24.80", "category": "汤品",
     "tags": ["热乎的"], "image": "10.jpg"},
    {"shop": "杨国福麻辣烫", "name": "麻辣烫", "price": "36.80", "category": "麻辣烫",
     "tags": ["微辣", "偏咸"], "image": "11.jpg"},
    {"shop": "米仓食堂", "name": "金枪鱼牛油果拌饭", "price": "47.90", "category": "拌饭",
     "tags": ["清淡"], "image": "12.jpg"},
    {"shop": "chuachua卤肉饭", "name": "卤肉饭", "price": "34.00", "category": "盖饭",
     "tags": ["偏甜"], "image": "13.jpg"},
    {"shop": "百年神厨（川大店）", "name": "麻婆豆腐", "price": "15.00", "category": "热菜",
     "tags": ["偏辣"], "image": "14.jpg"},
    {"shop": "望江东1食堂岳池米粉", "name": "排骨米粉", "price": "5.00", "category": "米粉",
     "tags": ["偏辣"], "image": "18.jpg"},
    {"shop": "望江活动中心食堂", "name": "贵州蘸水菜", "price": "12.00", "category": "热菜",
     "tags": ["偏辣"], "image": "19.jpg"},
    # ---- 甜点（3 道，只带一级标签） ----
    {"shop": "BerBer希腊酸奶（玉林店）", "name": "栗子莓莓酸奶碗", "price": "36.00", "category": "酸奶碗",
     "group": "甜点", "tags": [], "image": "15.jpg"},
    {"shop": "满记甜品", "name": "芒果白雪黑糯米甜甜", "price": "23.20", "category": "甜品",
     "group": "甜点", "tags": [], "image": "16.jpg"},
    {"shop": "和熟 · 巴斯克芝士蛋糕", "name": "双拼巴斯克乳酪蛋糕切角", "price": "26.80", "category": "蛋糕",
     "group": "甜点", "tags": [], "image": "17.jpg"},
]

# 学籍名单：学号 + 姓名 + 学院，三重核验的数据源
# 不内置任何假学籍：学籍只有一条来源——``data/students.csv``（``import_students`` 导入）。
# 想临时造测试学号，请用 ``import_students`` 或直接在后台建。
ROSTER: list[dict] = []

DEMO_ADMIN_USERNAME = "admin"
DEMO_ADMIN_PASSWORD = os.environ.get("DEMO_ADMIN_PASSWORD", "admin123456")

# 随仓库提交的菜品图；执行时复制到 MEDIA_ROOT/dishes/
SEED_MEDIA_DIR = Path(__file__).resolve().parents[2] / "seed_media" / "dishes"
DISH_MEDIA_SUBDIR = "dishes"


class Command(BaseCommand):
    help = "导入菜品数据：17 个档口 + 18 道菜（学籍由 import_students 负责）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--wipe",
            action="store_true",
            help="先清空全部菜品与档口（含图片引用）再按清单重建，适合清单全量托管菜品时使用",
        )
        parser.add_argument(
            "--reset",
            action="store_true",
            help="只删除清单里同名的旧菜品/档口再导入（不清别的）",
        )
        parser.add_argument(
            "--admin",
            action="store_true",
            help=f"额外创建后台账号 {DEMO_ADMIN_USERNAME}（密码见 DEMO_ADMIN_PASSWORD）",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["wipe"]:
            self._wipe()
        elif options["reset"]:
            self._reset()

        shops, shop_created = self._seed_shops()
        tag_map = self._seed_tags()
        dish_created, dish_updated, tagged_count = self._seed_dishes(shops, tag_map)
        roster_created = self._seed_roster()

        if options["admin"]:
            self._seed_admin()

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("菜品数据导入完成"))
        self.stdout.write(f"  档口   {Shop.objects.count():>3} 家（本次新增 {shop_created}）")
        self.stdout.write(f"  菜品   {Dish.objects.count():>3} 道（新增 {dish_created}，已存在 {dish_updated}）")
        self.stdout.write(f"  标签   {DishTag.objects.count():>3} 种（本次给 {tagged_count} 道菜打了标签）")
        self.stdout.write(f"  学籍   {len(ROSTER)} 条（本次新增 {roster_created}；真实名单见 import_students）")
        self.stdout.write("")
        self.stdout.write("试用流程：")
        self.stdout.write("  1) POST /api/auth/register/  注册一个账号")
        self.stdout.write("  2) 先导入学籍：python manage.py import_students data/students.csv")
        self.stdout.write("  3) GET  /api/dishes/random/?source=canteen")
        self.stdout.write("  4) POST /api/checkins/  →  POST /api/votes/  →  POST /api/votes/1/cast/")

    # -- 内部步骤 ---------------------------------------------------------
    def _wipe(self) -> None:
        """清空菜品与档口两张表。

        菜品是「清单托管」的：删掉后重新建，菜名会变、id 会变。
        打卡记录（``Checkin.dish``）是 SET_NULL，菜名还在 ``dish_name`` 里，不会丢；
        但挂在已删菜品上的点赞/收藏/举报指向的是旧 id，一并清掉，免得列表里出现幽灵条目。
        """
        dish_count = Dish.objects.count()
        shop_count = Shop.objects.count()
        for model in (Like, Favorite, Report):
            model.objects.filter(target_type=TargetType.DISH).delete()
        Shop.objects.all().delete()  # 档口删掉，底下的菜跟着级联删
        Dish.objects.all().delete()  # 兜底：没有档口的孤儿菜
        MediaBlob.objects.filter(name__startswith=f"{DISH_MEDIA_SUBDIR}/").delete()  # 菜品图本体
        self.stdout.write(
            self.style.WARNING(f"已清空菜品 {dish_count} 道 / 档口 {shop_count} 家（含菜品图片引用）")
        )

    def _reset(self) -> None:
        shop_names = [item["name"] for item in SHOPS]
        dish_names = [item["name"] for item in DISHES]
        Dish.objects.filter(name__in=dish_names).delete()
        Shop.objects.filter(name__in=shop_names).delete()
        # 只删「占位账号」：学号在名单里、且没有可用密码（真人账号不动）
        removed = 0
        for item in ROSTER:
            placeholder = User.objects.filter(
                student_id=item["student_id"], name=item["name"], college=item["college"]
            ).first()
            if placeholder and placeholder.is_roster_placeholder:
                placeholder.delete()
                removed += 1
        self.stdout.write(
            self.style.WARNING(f"已清理同名演示数据（档口 {len(shop_names)} / 菜品 {len(dish_names)} / 学籍 {removed}）")
        )

    def _seed_shops(self) -> tuple[dict[str, Shop], int]:
        result: dict[str, Shop] = {}
        created_count = 0
        for item in SHOPS:
            shop, created = Shop.objects.get_or_create(
                name=item["name"],
                defaults={
                    "type": item["type"],
                    "location": item["location"],
                    "status": Shop.Status.OPEN,
                },
            )
            if not created:
                changed_fields = []
                if shop.type != item["type"]:
                    shop.type = item["type"]
                    changed_fields.append("type")
                if shop.location != item["location"]:
                    shop.location = item["location"]
                    changed_fields.append("location")
                if changed_fields:
                    shop.save(update_fields=changed_fields)
            if created:
                created_count += 1
            result[item["name"]] = shop
        return result, created_count

    def _seed_tags(self) -> dict[str, DishTag]:
        """标签表本身（微辣 / 偏甜 / 热乎的 …），幂等。"""
        result: dict[str, DishTag] = {}
        for item in TAGS:
            tag, created = DishTag.objects.get_or_create(
                name=item["name"],
                defaults={"kind": item["kind"], "sort": item["sort"]},
            )
            if not created and (tag.kind != item["kind"] or tag.sort != item["sort"]):
                tag.kind = item["kind"]
                tag.sort = item["sort"]
                tag.save(update_fields=["kind", "sort"])
            result[item["name"]] = tag
        return result

    def _attach_image(self, dish: Dish, filename: str) -> None:
        """把仓库里的图片写进图片存储（默认是数据库 blob），挂到 ``dish.image`` 上。

        项目用的是 ``DatabaseStorage``：图片字节存 ``media_blobs`` 表、URL 指向
        ``/api/media/<name>``，所以不能只写一个路径字符串（那样接口会 404），
        必须走 storage.save 把字节真正存进去。名字固定为 ``dishes/seed-<文件名>``，
        重复跑 seed 不会产生新副本。
        """
        source = SEED_MEDIA_DIR / filename
        if not source.exists():
            self.stdout.write(self.style.WARNING(f"  图片缺失，跳过：{filename}"))
            return

        field = Dish._meta.get_field("image")
        storage = field.storage
        name = f"{DISH_MEDIA_SUBDIR}/seed-{filename}"
        if not storage.exists(name):
            with source.open("rb") as handle:
                storage.save(name, ContentFile(handle.read()))
        if dish.image.name != name:
            dish.image.name = name
            dish.save(update_fields=["image"])

    def _seed_dishes(self, shops: dict[str, Shop], tags: dict[str, DishTag]) -> tuple[int, int, int]:
        created = updated = tagged = 0
        for item in DISHES:
            shop = shops[item["shop"]]
            dish = Dish.objects.filter(shop=shop, name=item["name"]).first()

            if dish is None:
                dish = Dish.objects.create(
                    shop=shop,
                    name=item["name"],
                    price=item["price"],
                    category=item["category"],
                    description=item.get("description", ""),
                    likes=item.get("likes", 0),
                    favorites=item.get("favorites", 0),
                )
                created += 1
            else:
                updated += 1

            # 图片：清单里给了文件名就写进图片存储再落库
            image_name = item.get("image")
            if image_name:
                self._attach_image(dish, image_name)

            # 标签是菜品字段，幂等覆盖；只对 seed 自己的演示菜这样做
            # 一级标签（默认美食）+ 二级标签（可为空）
            group = tags[item.get("group", "美食")]
            if not group.is_category:
                raise ValueError(f"{item['name']} 的 group 必须是一级标签：{group.name}")
            dish.tags.set([group] + [tags[name] for name in item["tags"]])
            tagged += 1
        return created, updated, tagged

    def _seed_roster(self) -> int:
        created = 0
        for item in ROSTER:
            # 学号已被真人账号占用就跳过，绝不覆盖真实绑定
            if User.objects.filter(student_id=item["student_id"]).exists():
                continue
            user = User(
                username=f"roster_{item['student_id']}",
                student_id=item["student_id"],
                name=item["name"],
                college=item["college"],
                role=User.Role.STUDENT,
                status=User.Status.NORMAL,
                is_active=True,
            )
            user.set_unusable_password()  # 占位账号：不可登录，只作为学籍名单
            user.save()
            created += 1
        return created

    def _seed_admin(self) -> None:
        user, created = User.objects.get_or_create(
            username=DEMO_ADMIN_USERNAME,
            defaults={
                "name": "管理员",
                "role": User.Role.ADMIN,
                "is_staff": True,
                "is_superuser": True,
                "college": "后勤服务中心",
            },
        )
        if created:
            user.set_password(DEMO_ADMIN_PASSWORD)
            user.save(update_fields=["password"])
            self.stdout.write(
                self.style.WARNING(
                    f"已创建后台账号 {DEMO_ADMIN_USERNAME} / {DEMO_ADMIN_PASSWORD}（上线前请修改密码）"
                )
            )
        else:
            self.stdout.write(f"后台账号 {DEMO_ADMIN_USERNAME} 已存在，未改动密码")