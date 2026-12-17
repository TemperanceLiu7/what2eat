"""接口自检：``python manage.py test``。

覆盖四条核心接口的完整链路（这三条用户明确要求「完整可用」）：
- ``/api/auth/bind-student/`` 三重核验 + 学号唯一
- ``/api/dishes/random/`` 加权随机 + 排除最近 4 条打卡 + source 过滤
- ``/api/checkins/`` 未核验 403 / 禁言 403 / 正常发布
- ``/api/votes/{id}/cast/`` 事务 + 唯一约束 + 过半结算
另外顺手覆盖点赞/收藏/收藏列表/举报和分页信封。
"""
from __future__ import annotations

from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    Checkin,
    Dish,
    DishTag,
    Favorite,
    Like,
    Report,
    Shop,
    User,
    Vote,
    VoteRecord,
)

REGISTER = "/api/auth/register/"
BIND = "/api/auth/bind-student/"
TOKEN = "/api/auth/token/"
RANDOM = "/api/dishes/random/"
DISHES = "/api/dishes/"
TAGS = "/api/dishes/tags/"
CHECKINS = "/api/checkins/"
LIKE = "/api/likes/toggle/"
FAVORITE = "/api/favorites/toggle/"
FAVORITES = "/api/favorites/"
REPORTS = "/api/reports/"
VOTES = "/api/votes/"


class BaseApiTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.canteen = Shop.objects.create(
            name="一食堂·三层小炒", type=Shop.Type.CANTEEN, location="东区一食堂 3F"
        )
        cls.night = Shop.objects.create(
            name="小摊·烤冷面", type=Shop.Type.NIGHT, location="北门小摊"
        )
        cls.dish_a = Dish.objects.create(
            shop=cls.canteen, name="牛肉拉面", price="13.00", category="面食",
            description="一清二白三红四绿", likes=47, favorites=14,
        )
        cls.dish_b = Dish.objects.create(
            shop=cls.canteen, name="干拌面", price="11.00", category="面食", likes=22, favorites=6
        )
        cls.dish_night = Dish.objects.create(
            shop=cls.night, name="烤冷面", price="9.00", category="小吃", likes=58, favorites=19
        )
        # 学籍名单（seed 里的占位账号等价物）
        for sid, name, college in (
            ("20230001", "张同学", "计算机学院"),
            ("20230002", "李同学", "外国语学院"),
            ("20230003", "王同学", "机械工程学院"),
        ):
            user = User(username=f"roster_{sid}", student_id=sid, name=name, college=college)
            user.set_unusable_password()
            user.save()

    # -- 便捷方法 ---------------------------------------------------------
    def new_client(self, username: str = "stu1") -> tuple[APIClient, str]:
        client = APIClient()
        response = client.post(
            REGISTER,
            {"username": username, "password": "pass1234", "name": username},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        token = response.json()["data"]["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client, token

    def bind(self, client: APIClient, sid="20230001", name="张同学", college="计算机学院"):
        return client.post(
            BIND, {"student_id": sid, "name": name, "college": college}, format="json"
        )

    def verified_client(self, username="stu1", sid="20230001", name="张同学", college="计算机学院"):
        client, _ = self.new_client(username)
        response = self.bind(client, sid, name, college)
        self.assertEqual(response.status_code, 200, response.content)
        return client


class AuthTests(BaseApiTest):
    def test_register_login_and_envelope(self):
        client, token = self.new_client("stu_a")
        self.assertTrue(token)

        payload = client.get(CHECKINS).json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["message"], "")
        self.assertIn("items", payload["data"])

        login = APIClient().post(TOKEN, {"username": "stu_a", "password": "pass1234"}, format="json")
        self.assertEqual(login.status_code, 200)
        data = login.json()["data"]
        self.assertIn("access", data)
        self.assertIn("refresh", data)
        self.assertIn("token", data)
        self.assertEqual(data["user"]["username"], "stu_a")
        self.assertFalse(data["user"]["verified"])

    def test_login_wrong_password_returns_unauthorized_code(self):
        self.new_client("stu_b")
        response = APIClient().post(TOKEN, {"username": "stu_b", "password": "wrong"}, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "UNAUTHORIZED")

    def test_register_duplicate_username(self):
        self.new_client("dup")
        response = APIClient().post(
            REGISTER, {"username": "dup", "password": "pass1234"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "INVALID_DATA")

    def test_bind_student_requires_matching_triple(self):
        client, _ = self.new_client("stu_c")

        wrong = self.bind(client, sid="20230001", name="张同学", college="外国语学院")
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.json()["code"], "INVALID_DATA")

        ok = self.bind(client)
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertTrue(ok.json()["ok"])
        self.assertTrue(ok.json()["data"]["user"]["verified"])
        self.assertEqual(ok.json()["data"]["user"]["student_id"], "20230001")

        me = User.objects.get(username="stu_c")
        self.assertTrue(me.is_verified)
        # 占位账号已被删除，学号不会被二次占用
        self.assertFalse(User.objects.filter(username="roster_20230001").exists())

    def test_bind_student_is_unique_per_account(self):
        self.verified_client("stu_d")
        other, _ = self.new_client("stu_e")
        response = self.bind(other)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "INVALID_DATA")
        self.assertIn("已被其他账号绑定", response.json()["message"])

    def test_bind_student_requires_login(self):
        response = APIClient().post(
            BIND, {"student_id": "20230001", "name": "张同学", "college": "计算机学院"}, format="json"
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "UNAUTHORIZED")


class RandomDishTests(BaseApiTest):
    def test_random_returns_single_dish_with_shop(self):
        response = APIClient().get(RANDOM, {"source": "canteen"})
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertTrue(body["ok"])
        dish = body["data"]["dish"]
        self.assertIn(dish["id"], [self.dish_a.id, self.dish_b.id])
        self.assertIn("shop", dish)
        self.assertEqual(dish["source"], "canteen")
        self.assertIn("likes", dish)

    def test_random_source_filters(self):
        response = APIClient().get(RANDOM, {"source": "night"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["dish"]["id"], self.dish_night.id)

    def test_random_invalid_source(self):
        response = APIClient().get(RANDOM, {"source": "spaceship"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "INVALID_DATA")

    def test_random_empty_source_returns_404(self):
        response = APIClient().get(RANDOM, {"source": "takeout"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "NOT_FOUND")

    def test_random_mine_requires_login(self):
        response = APIClient().get(RANDOM, {"source": "mine"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "UNAUTHORIZED")

    def test_random_mine_pools_like_favorite_and_checkin(self):
        """「想吃·吃过」= 点赞 ∪ 收藏 ∪ 自己打卡过的菜，只有这三个来源会进池。"""
        client, _ = self.new_client()
        client.post(LIKE, {"target_type": "dish", "target_id": self.dish_a.id}, format="json")
        client.post(FAVORITE, {"target_type": "dish", "target_id": self.dish_b.id}, format="json")
        me = User.objects.get(username="stu1")
        # 先记一条夜市的，再用 4 条更新的打卡把它挤出「最近 4 条」的排除窗口
        # 这 4 条用别的菜，避免把要点赞/收藏的菜也排除掉
        other_dish = Dish.objects.create(
            shop=self.canteen, name="窗口菜", price="9.00", category="热菜"
        )
        Checkin.objects.create(user=me, dish=self.dish_night)
        for _ in range(4):
            Checkin.objects.create(user=me, dish=other_dish)
        allowed = {self.dish_a.id, self.dish_b.id, self.dish_night.id}
        seen = set()
        for _ in range(40):
            response = client.get(RANDOM, {"source": "mine"})
            self.assertEqual(response.status_code, 200, response.content)
            dish_id = response.json()["data"]["dish"]["id"]
            self.assertIn(dish_id, allowed)
            seen.add(dish_id)
        # 40 次抽签下，三个来源的菜都应该出现过（权重都 > 0）
        self.assertEqual(seen, allowed)

    def test_random_mine_ignores_tag_and_price_filters(self):
        """「想吃·吃过」不叠标签和价位筛选：传了也不缩小自己的候选池。"""
        client, _ = self.new_client()
        client.post(LIKE, {"target_type": "dish", "target_id": self.dish_a.id}, format="json")
        response = client.get(
            RANDOM, {"source": "mine", "category": "甜点", "price_min": "999"}
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["dish"]["id"], self.dish_a.id)

    def test_random_mine_includes_freeform_checkin(self):
        """「今天吃了啥」自由填写的打卡（没关联菜品）也能被抽到。"""
        client, _ = self.new_client()
        Checkin.objects.create(user=User.objects.get(username="stu1"), title="自创沙拉碗")
        response = client.get(RANDOM, {"source": "mine"})
        self.assertEqual(response.status_code, 200, response.content)
        dish = response.json()["data"]["dish"]
        self.assertEqual(dish["name"], "自创沙拉碗")
        self.assertTrue(dish["fromCheckin"])
        self.assertIsNone(dish["id"])

    def test_random_mine_includes_liked_checkin(self):
        """点赞 / 收藏过的打卡，即使没关联菜品也进候选池。"""
        client, _ = self.new_client()
        other, _ = self.new_client("stu2")
        checkin = Checkin.objects.create(
            user=User.objects.get(username="stu2"), title="别人的火鸡面"
        )
        client.post(LIKE, {"target_type": "checkin", "target_id": checkin.id}, format="json")
        response = client.get(RANDOM, {"source": "mine"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["dish"]["name"], "别人的火鸡面")

    def test_random_mine_ignores_other_users_data(self):
        """别人点赞 / 打卡的菜不能进我的候选池。"""
        client, _ = self.new_client()
        other, _ = self.new_client("stu2")
        other.post(LIKE, {"target_type": "dish", "target_id": self.dish_b.id}, format="json")
        Checkin.objects.create(user=User.objects.get(username="stu2"), dish=self.dish_night)
        response = client.get(RANDOM, {"source": "mine"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "NOT_FOUND")

    def test_random_mine_empty_pool_returns_404(self):
        client, _ = self.new_client()
        response = client.get(RANDOM, {"source": "mine"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "NOT_FOUND")

    def test_random_excludes_recent_four_checkins(self):
        """4 道菜被最近打卡占掉后，只剩第 5 道可抽 —— 结果必然唯一。"""
        shop = Shop.objects.create(name="新档口", type=Shop.Type.RESTAURANT)
        dishes = [
            Dish.objects.create(shop=shop, name=f"菜{i}", price="10.00", category="热菜")
            for i in range(5)
        ]
        client = self.verified_client("stu_f", "20230003", "王同学", "机械工程学院")
        user = User.objects.get(username="stu_f")
        for dish in dishes[:4]:
            client.post(
                CHECKINS, {"content": f"吃了{dish.name}", "dish_id": dish.id}, format="json"
            )
        Checkin.objects.filter(user=user).count()
        self.assertEqual(Checkin.objects.filter(user=user).count(), 4)

        for _ in range(5):
            response = client.get(RANDOM, {"source": "restaurant"})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()["data"]["dish"]["id"], dishes[4].id)


class PriceRangeTests(BaseApiTest):
    """价位筛选：price_min / price_max 都是硬过滤，两端含端点。

    基础数据：牛肉拉面 13 元、干拌面 11 元（食堂），烤冷面 9 元（小摊）。
    """

    def test_price_max_only_limits_cheap_dishes(self):
        for _ in range(5):
            response = APIClient().get(RANDOM, {"price_max": "10"})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()["data"]["dish"]["id"], self.dish_night.id)

    def test_price_min_only_drops_cheaper_dishes(self):
        seen = set()
        for _ in range(15):
            response = APIClient().get(RANDOM, {"price_min": "11"})
            self.assertEqual(response.status_code, 200, response.content)
            seen.add(response.json()["data"]["dish"]["id"])
        self.assertEqual(seen, {self.dish_a.id, self.dish_b.id})

    def test_price_range_is_inclusive_on_both_ends(self):
        response = APIClient().get(RANDOM, {"price_min": "13", "price_max": "13"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["dish"]["id"], self.dish_a.id)

    def test_price_range_echoed_in_payload(self):
        body = APIClient().get(RANDOM, {"price_min": "0", "price_max": "10"}).json()
        self.assertEqual(body["data"]["priceRange"], {"min": 0.0, "max": 10.0})

    def test_price_combines_with_source(self):
        """小摊只有 9 元的烤冷面：10-20 元 + 小摊必然抽空。"""
        response = APIClient().get(
            RANDOM, {"source": "night", "price_min": "10", "price_max": "20"}
        )
        self.assertEqual(response.status_code, 404)
        body = response.json()
        self.assertEqual(body["code"], "NOT_FOUND")
        self.assertIn("10–20 元", body["message"])

    def test_empty_price_bucket_message_mentions_range(self):
        response = APIClient().get(RANDOM, {"source": "canteen", "price_max": "10"})
        self.assertEqual(response.status_code, 404)
        self.assertIn("10 元以内", response.json()["message"])

    def test_invalid_price_params(self):
        for params in (
            {"price_min": "abc"},
            {"price_max": "-1"},
            {"price_min": "20", "price_max": "10"},
        ):
            response = APIClient().get(RANDOM, params)
            self.assertEqual(response.status_code, 400, params)
            self.assertEqual(response.json()["code"], "INVALID_DATA")


class DishTagTests(BaseApiTest):
    """摇一摇的标签筛选：标签是菜品字段，选了就硬过滤。"""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.t_spicy = DishTag.objects.create(name="微辣", kind=DishTag.Kind.TASTE, sort=10)
        cls.t_hot = DishTag.objects.create(name="热乎的", kind=DishTag.Kind.TEMP, sort=80)
        cls.t_sweet = DishTag.objects.create(name="偏甜", kind=DishTag.Kind.TASTE, sort=50)
        # 牛肉拉面：微辣 + 热乎的；干拌面：偏甜；烤冷面：微辣
        cls.dish_a.tags.set([cls.t_spicy, cls.t_hot])
        cls.dish_b.tags.set([cls.t_sweet])
        cls.dish_night.tags.set([cls.t_spicy])

    def test_tag_list_only_returns_tags_with_dishes(self):
        DishTag.objects.create(name="凉的", kind=DishTag.Kind.TEMP, sort=90)  # 没有菜
        response = APIClient().get(TAGS)
        self.assertEqual(response.status_code, 200, response.content)
        items = response.json()["data"]["items"]
        self.assertEqual([tag["name"] for tag in items], ["微辣", "偏甜", "热乎的"])
        self.assertEqual(items[0]["dishCount"], 2)

    def test_random_filtered_by_tag_only_picks_tagged_dishes(self):
        for _ in range(10):
            response = APIClient().get(RANDOM, {"tag": "微辣"})
            self.assertEqual(response.status_code, 200, response.content)
            dish = response.json()["data"]["dish"]
            self.assertIn("微辣", dish["tags"])
            self.assertIn(dish["id"], [self.dish_a.id, self.dish_night.id])

    def test_random_tag_and_source_intersection(self):
        response = APIClient().get(RANDOM, {"tag": "微辣", "source": "canteen"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["dish"]["id"], self.dish_a.id)

    def test_random_multiple_tags_are_intersected(self):
        response = APIClient().get(RANDOM, {"tag": "微辣,热乎的"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["dish"]["id"], self.dish_a.id)

    def test_random_unknown_tag_returns_404(self):
        response = APIClient().get(RANDOM, {"tag": "凉的"})
        self.assertEqual(response.status_code, 404)
        self.assertIn("凉的", response.json()["message"])

    def test_dish_list_can_filter_by_tag(self):
        response = APIClient().get(DISHES, {"tag": "微辣"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["total"], 2)

    def test_dish_payload_carries_tags(self):
        response = APIClient().get(f"/api/dishes/{self.dish_a.id}/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["dish"]["tags"], ["微辣", "热乎的"])


class DishTagLevelTests(BaseApiTest):
    """两级标签：一级（美食/奶茶/甜点）必选，二级（微辣…）可选且只对美食出现。"""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.c_food = DishTag.objects.create(name="美食", kind=DishTag.Kind.CATEGORY, sort=1)
        cls.c_milk = DishTag.objects.create(name="奶茶", kind=DishTag.Kind.CATEGORY, sort=2)
        cls.c_dessert = DishTag.objects.create(name="甜点", kind=DishTag.Kind.CATEGORY, sort=3)
        cls.t_spicy = DishTag.objects.create(name="微辣", kind=DishTag.Kind.TASTE, sort=110)
        # 牛肉拉面：美食 + 微辣；干拌面：美食（没有二级）；烤冷面：奶茶
        cls.dish_a.tags.set([cls.c_food, cls.t_spicy])
        cls.dish_b.tags.set([cls.c_food])
        cls.dish_night.tags.set([cls.c_milk])

    def test_level1_tags_only_returns_categories(self):
        response = APIClient().get(TAGS, {"level": 1})
        self.assertEqual(response.status_code, 200, response.content)
        items = response.json()["data"]["items"]
        self.assertEqual([tag["name"] for tag in items], ["美食", "奶茶"])
        self.assertEqual({tag["level"] for tag in items}, {1})

    def test_level2_tags_scoped_to_category(self):
        food = APIClient().get(TAGS, {"level": 2, "category": "美食"}).json()["data"]["items"]
        self.assertEqual([tag["name"] for tag in food], ["微辣"])
        # 奶茶没有二级标签：前端据此不弹二级框
        milk = APIClient().get(TAGS, {"level": 2, "category": "奶茶"}).json()["data"]["items"]
        self.assertEqual(milk, [])

    def test_random_filters_by_level1_category(self):
        for _ in range(6):
            response = APIClient().get(RANDOM, {"category": "奶茶"})
            self.assertEqual(response.status_code, 200, response.content)
            dish = response.json()["data"]["dish"]
            self.assertEqual(dish["categoryTag"], "奶茶")
            self.assertEqual(dish["id"], self.dish_night.id)

    def test_random_combines_category_and_level2_tag(self):
        response = APIClient().get(RANDOM, {"category": "美食", "tag": "微辣"})
        self.assertEqual(response.status_code, 200, response.content)
        dish = response.json()["data"]["dish"]
        self.assertEqual(dish["id"], self.dish_a.id)
        self.assertEqual(dish["categoryTag"], "美食")
        self.assertEqual(dish["tags"], ["微辣"])

    def test_random_tag_not_applicable_to_category_returns_404(self):
        response = APIClient().get(RANDOM, {"category": "奶茶", "tag": "微辣"})
        self.assertEqual(response.status_code, 404)
        self.assertIn("奶茶", response.json()["message"])

    def test_dish_payload_separates_level1_and_level2(self):
        body = APIClient().get(f"/api/dishes/{self.dish_b.id}/").json()["data"]["dish"]
        self.assertEqual(body["categoryTag"], "美食")
        self.assertEqual(body["tags"], [])

    def test_dish_list_filters_level2_tag(self):
        response = APIClient().get(DISHES, {"tag": "微辣"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["total"], 1)


class SeedTagInvariantTests(TestCase):
    """``seed`` 出来的每道菜都必须有一个一级标签；奶茶/甜点不带二级标签。"""

    def test_every_seeded_dish_has_exactly_one_level1_tag(self):
        call_command("seed", verbosity=0)
        for dish in Dish.objects.prefetch_related("tags"):
            level1 = [tag for tag in dish.tags.all() if tag.is_category]
            self.assertEqual(len(level1), 1, f"{dish.name} 的一级标签数量不对：{level1}")

    def test_milk_and_dessert_dishes_have_no_level2_tags(self):
        call_command("seed", verbosity=0)
        for dish in Dish.objects.prefetch_related("tags"):
            group = next(tag.name for tag in dish.tags.all() if tag.is_category)
            if group in {"奶茶", "甜点"}:
                level2 = [tag.name for tag in dish.tags.all() if not tag.is_category]
                self.assertEqual(level2, [], f"{dish.name} 不该有二级标签：{level2}")


class CheckinTests(BaseApiTest):
    def test_checkin_requires_verified(self):
        client, _ = self.new_client("stu_g")
        response = client.post(CHECKINS, {"content": "好吃"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "UNVERIFIED")

    def test_checkin_requires_login(self):
        response = APIClient().post(CHECKINS, {"content": "好吃"}, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "UNAUTHORIZED")

    def test_checkin_list_anonymous_ok(self):
        """未登录也要能看打卡广场（曾经因为点赞集合查询炸成 500）。"""
        self.verified_client("stu_anon").post(
            CHECKINS, {"content": "公开打卡", "visibility": "public"}, format="json"
        )
        response = APIClient().get(CHECKINS)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertGreaterEqual(body["data"]["total"], 1)
        item = body["data"]["items"][0]
        self.assertIn("likes", item)
        self.assertIn("favorited", item)

    def test_checkin_create_and_list(self):
        client = self.verified_client("stu_h")
        response = client.post(
            CHECKINS,
            {"content": "三食堂牛肉面，加了个蛋", "dish_name": "牛肉拉面"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["message"], "打卡成功")
        self.assertEqual(body["data"]["checkin"]["dishName"], "牛肉拉面")
        self.assertTrue(body["data"]["checkin"]["at"] > 0)

        listing = client.get(CHECKINS).json()["data"]
        self.assertEqual(listing["total"], 1)
        item = listing["items"][0]
        self.assertEqual(item["content"], "三食堂牛肉面，加了个蛋")
        self.assertEqual(item["who"], "张同学")  # 绑定学籍后姓名以学籍为准
        self.assertFalse(item["liked"])

    def test_checkin_muted_user_blocked(self):
        client = self.verified_client("stu_i", "20230002", "李同学", "外国语学院")
        user = User.objects.get(username="stu_i")
        user.status = User.Status.MUTED
        user.ban_until = timezone.now() + timedelta(days=1)
        user.save(update_fields=["status", "ban_until"])

        response = client.post(CHECKINS, {"content": "还能发吗"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "BANNED")

    def test_checkin_blank_content_rejected(self):
        client = self.verified_client("stu_j", "20230002", "李同学", "外国语学院")
        response = client.post(CHECKINS, {"content": "   "}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "INVALID_DATA")


class LikeFavoriteTests(BaseApiTest):
    def test_like_toggle_updates_counter(self):
        client = self.verified_client("stu_k")
        first = client.post(
            LIKE, {"target_type": "dish", "target_id": self.dish_a.id}, format="json"
        )
        self.assertEqual(first.status_code, 200, first.content)
        self.assertTrue(first.json()["data"]["liked"])
        self.dish_a.refresh_from_db()
        self.assertEqual(self.dish_a.likes, 48)

        second = client.post(
            LIKE, {"target_type": "dish", "target_id": self.dish_a.id}, format="json"
        )
        self.assertFalse(second.json()["data"]["liked"])
        self.dish_a.refresh_from_db()
        self.assertEqual(self.dish_a.likes, 47)
        self.assertEqual(Like.objects.count(), 0)

    def test_favorite_toggle_and_list(self):
        client = self.verified_client("stu_l")
        response = client.post(
            FAVORITE, {"target_type": "dish", "target_id": self.dish_a.id}, format="json"
        )
        self.assertTrue(response.json()["data"]["favorited"])
        self.dish_a.refresh_from_db()
        self.assertEqual(self.dish_a.favorites, 15)

        items = client.get(FAVORITES).json()["data"]["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], self.dish_a.id)   # 菜品类收藏直接展开
        self.assertEqual(items[0]["name"], "牛肉拉面")
        self.assertTrue(items[0]["favorited"])
        self.assertEqual(Favorite.objects.count(), 1)

    def test_toggle_rejects_unknown_target(self):
        client = self.verified_client("stu_m")
        response = client.post(
            LIKE, {"target_type": "dish", "target_id": 999999}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "INVALID_DATA")


class VoteTests(BaseApiTest):
    def test_cast_vote_is_idempotent_guarded(self):
        client = self.verified_client("stu_n")
        created = client.post(
            VOTES, {"title": "今晚吃不吃鸡公煲", "target": "西门鸡公煲", "target_count": 3}, format="json"
        )
        self.assertEqual(created.status_code, 201, created.content)
        vote = created.json()["data"]["vote"]
        self.assertEqual(vote["status"], "ongoing")
        self.assertEqual(vote["need"], 2)  # floor(3/2)+1

        cast = client.post(f"{VOTES}{vote['id']}/cast/", {"option": "agree"}, format="json")
        self.assertEqual(cast.status_code, 200, cast.content)
        self.assertEqual(cast.json()["data"]["vote"]["agree_count"], 1)
        self.assertEqual(cast.json()["data"]["vote"]["status"], "ongoing")

        again = client.post(f"{VOTES}{vote['id']}/cast/", {"option": "disagree"}, format="json")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.json()["code"], "ALREADY_VOTED")

    def test_vote_passes_after_majority(self):
        creator = self.verified_client("stu_o")
        vote = creator.post(VOTES, {"title": "去吃火锅", "target_count": 3}, format="json").json()["data"]["vote"]

        creator.post(f"{VOTES}{vote['id']}/cast/", {"option": "agree"}, format="json")
        other = self.verified_client("stu_p", "20230002", "李同学", "外国语学院")
        result = other.post(f"{VOTES}{vote['id']}/cast/", {"option": "agree"}, format="json")

        body = result.json()["data"]["vote"]
        self.assertEqual(body["agree_count"], 2)
        self.assertEqual(body["status"], "passed")
        self.assertEqual(body["statusText"], "通过")

        third = self.verified_client("stu_q", "20230003", "王同学", "机械工程学院")
        closed = third.post(f"{VOTES}{vote['id']}/cast/", {"option": "disagree"}, format="json")
        self.assertEqual(closed.status_code, 409)
        self.assertEqual(closed.json()["code"], "VOTE_CLOSED")

    def test_vote_rejected_after_majority_disagree(self):
        creator = self.verified_client("stu_r")
        vote = creator.post(VOTES, {"title": "吃不吃夜宵", "target_count": 2}, format="json").json()["data"]["vote"]
        need = vote["need"]
        self.assertEqual(need, 2)

        creator.post(f"{VOTES}{vote['id']}/cast/", {"option": "disagree"}, format="json")
        other = self.verified_client("stu_s", "20230002", "李同学", "外国语学院")
        body = other.post(f"{VOTES}{vote['id']}/cast/", {"option": "disagree"}, format="json").json()["data"]["vote"]
        self.assertEqual(body["status"], "rejected")

    def test_vote_expired_deadline(self):
        client = self.verified_client("stu_t")
        vote = client.post(VOTES, {"title": "过期投票", "target_count": 2}, format="json").json()["data"]["vote"]
        Vote.objects.filter(pk=vote["id"]).update(deadline=timezone.now() - timedelta(minutes=1))

        response = client.post(f"{VOTES}{vote['id']}/cast/", {"option": "agree"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "VOTE_CLOSED")
        self.assertEqual(Vote.objects.get(pk=vote["id"]).status, Vote.Status.EXPIRED)

    def test_vote_requires_verified(self):
        client, _ = self.new_client("stu_u")
        response = client.post(VOTES, {"title": "没核验能不能投票", "target_count": 3}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "UNVERIFIED")

    def test_vote_list_includes_my_option(self):
        client = self.verified_client("stu_v")
        vote = client.post(VOTES, {"title": "列表回显", "target_count": 4}, format="json").json()["data"]["vote"]
        client.post(f"{VOTES}{vote['id']}/cast/", {"option": "agree"}, format="json")

        listing = client.get(VOTES).json()["data"]
        self.assertEqual(listing["total"], 1)
        self.assertEqual(listing["items"][0]["my_option"], "agree")
        self.assertEqual(listing["items"][0]["agree"], 1)


class ReportAndPaginationTests(BaseApiTest):
    def test_report_increments_report_count(self):
        client = self.verified_client("stu_w")
        author = self.verified_client("stu_x", "20230002", "李同学", "外国语学院")
        checkin = author.post(CHECKINS, {"content": "内容有问题"}, format="json").json()["data"]["checkin"]
        reported = User.objects.get(username="stu_x")

        response = client.post(
            REPORTS,
            {
                "reported_id": reported.id,
                "target_type": "checkin",
                "target_id": checkin["id"],
                "reason": "内容与食堂无关",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["data"]["reportCount"], 1)
        self.assertEqual(Report.objects.count(), 1)

        duplicate = client.post(
            REPORTS,
            {
                "reported_id": reported.id,
                "target_type": "checkin",
                "target_id": checkin["id"],
                "reason": "再举报一次",
            },
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(duplicate.json()["code"], "INVALID_DATA")

    def test_dish_list_pagination_envelope(self):
        for i in range(12):
            Dish.objects.create(
                shop=self.canteen, name=f"批量菜{i}", price="10.00", category="热菜"
            )
        response = APIClient().get(DISHES, {"page": 1, "page_size": 5})
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["page_size"], 5)
        self.assertEqual(len(data["items"]), 5)
        self.assertEqual(data["total"], 15)
        self.assertEqual(data["pages"], 3)

        page2 = APIClient().get(DISHES, {"page": 2, "page_size": 5}).json()["data"]
        self.assertEqual(page2["page"], 2)
        self.assertEqual(len(page2["items"]), 5)

    def test_cors_headers_on_real_request(self):
        """普通请求（不只是预检）也必须带回 Access-Control-Allow-Origin。

        线上曾经出过「预检 200 有头、真实请求没有头」的情况，浏览器会直接拦掉响应，
        前端只看到一个泛泛的网络错误，很难查。
        """
        origin = "https://what2eat-campus.netlify.app"
        response = APIClient().get(DISHES, HTTP_ORIGIN=origin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Access-Control-Allow-Origin"], origin)
        self.assertIn("Origin", response.headers.get("Vary", ""))

    def test_cors_preflight(self):
        response = APIClient().options(
            RANDOM,
            HTTP_ORIGIN="http://localhost:5173",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["Access-Control-Allow-Origin"], "http://localhost:5173")

class VoteReviewTests(BaseApiTest):
    """申请复审：只有参与者/发起人能对已结算的投票发起，且只能复审一次。"""

    def _settled_vote(self, creator, voter, target_count=3):
        """建一个 target_count 人的投票，两人同意 → 直接 passed。"""
        vote = creator.post(
            VOTES, {"title": "晚饭吃鸡公煲", "target_count": target_count}, format="json"
        ).json()["data"]["vote"]
        creator.post(f"{VOTES}{vote['id']}/cast/", {"option": "agree"}, format="json")
        voter.post(f"{VOTES}{vote['id']}/cast/", {"option": "agree"}, format="json")
        return vote

    def test_review_requires_settled_vote(self):
        client = self.verified_client("rev_a")
        vote = client.post(VOTES, {"title": "还在投", "target_count": 6}, format="json").json()[
            "data"
        ]["vote"]

        response = client.post(f"{VOTES}{vote['id']}/review/", {}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], "INVALID_DATA")

    def test_participant_can_request_review_and_target_expands(self):
        creator = self.verified_client("rev_b")
        voter = self.verified_client("rev_voter", "20230002", "李同学", "外国语学院")
        vote = self._settled_vote(creator, voter)

        listing = creator.get(VOTES).json()["data"]["items"]
        settled = next(v for v in listing if v["id"] == vote["id"])
        self.assertEqual(settled["status"], "passed")
        self.assertFalse(settled["reviewedBy"])

        response = voter.post(f"{VOTES}{vote['id']}/review/", {}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual(data["originalId"], vote["id"])
        # 3 人 → 3 + max(2, 1) = 5 人，need = 3
        self.assertEqual(data["targetCount"], 5)
        self.assertEqual(data["need"], 3)
        self.assertEqual(data["vote"]["status"], "ongoing")
        self.assertTrue(data["vote"]["isReview"])
        self.assertEqual(data["vote"]["reviewOf"], vote["id"])

        # 列表里原投票应被标记为「已复审」
        after = creator.get(VOTES).json()["data"]["items"]
        self.assertTrue(next(v for v in after if v["id"] == vote["id"])["reviewedBy"])

    def test_outsider_cannot_request_review(self):
        creator = self.verified_client("rev_c")
        voter = self.verified_client("rev_voter", "20230002", "李同学", "外国语学院")
        vote = self._settled_vote(creator, voter)

        outsider = self.verified_client("rev_d", "20230003", "王同学", "机械工程学院")
        response = outsider.post(f"{VOTES}{vote['id']}/review/", {}, format="json")
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["code"], "FORBIDDEN")

    def test_review_only_once(self):
        creator = self.verified_client("rev_e")
        voter = self.verified_client("rev_voter", "20230002", "李同学", "外国语学院")
        vote = self._settled_vote(creator, voter)

        first = creator.post(f"{VOTES}{vote['id']}/review/", {}, format="json")
        self.assertEqual(first.status_code, 201, first.content)

        second = creator.post(f"{VOTES}{vote['id']}/review/", {}, format="json")
        self.assertEqual(second.status_code, 400, second.content)
        self.assertIn("复审过", second.json()["message"])

    def test_review_vote_cannot_be_reviewed_again(self):
        creator = self.verified_client("rev_f")
        voter = self.verified_client("rev_voter", "20230002", "李同学", "外国语学院")
        vote = self._settled_vote(creator, voter)
        review_id = creator.post(f"{VOTES}{vote['id']}/review/", {}, format="json").json()["data"][
            "vote"
        ]["id"]

        # 复审投票本身（哪怕还在进行中）也不能再被复审
        response = creator.post(f"{VOTES}{review_id}/review/", {}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("复审投票", response.json()["message"])


class DishCommentTests(BaseApiTest):
    """菜品评论：列表免登录可看，发表与打卡同规格（已登录 + 已核验 + 未禁言），
    文字 ≤100 字符 + 最多 1 张图。"""

    def comments_url(self, dish_id: int) -> str:
        return f"/api/dishes/{dish_id}/comments/"

    def detail_url(self, dish_id: int) -> str:
        return f"/api/dishes/{dish_id}/"

    def test_list_is_public_and_starts_empty(self):
        response = APIClient().get(self.comments_url(self.dish_a.id))
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["total"], 0)
        self.assertEqual(data["items"], [])

    def test_create_requires_login(self):
        response = APIClient().post(
            self.comments_url(self.dish_a.id), {"text": "好吃"}, format="json"
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "UNAUTHORIZED")

    def test_create_requires_verified_student(self):
        """已注册但没核验学号：与打卡同规格，403 UNVERIFIED。"""
        client, _ = self.new_client("cm_g")
        response = client.post(
            self.comments_url(self.dish_a.id), {"text": "还没核验能发吗"}, format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["code"], "UNVERIFIED")

    def test_create_then_anyone_can_read(self):
        author = self.verified_client("cm_a")
        created = author.post(
            self.comments_url(self.dish_a.id), {"text": "分量足，汤头很鲜"}, format="json"
        )
        self.assertEqual(created.status_code, 201, created.content)
        body = created.json()
        self.assertEqual(body["message"], "评论成功")
        self.assertEqual(body["data"]["total"], 1)
        self.assertEqual(body["data"]["comment"]["who"], "张同学")

        # 匿名也能看
        listing = APIClient().get(self.comments_url(self.dish_a.id)).json()["data"]
        self.assertEqual(listing["total"], 1)
        self.assertEqual(listing["items"][0]["text"], "分量足，汤头很鲜")
        self.assertFalse(listing["items"][0]["isMine"])
        self.assertTrue(listing["items"][0]["at"] > 0)

        # 作者自己看得到 isMine，菜品详情带 commentCount
        mine = author.get(self.comments_url(self.dish_a.id)).json()["data"]["items"]
        self.assertTrue(mine[0]["isMine"])
        detail = APIClient().get(self.detail_url(self.dish_a.id)).json()["data"]["dish"]
        self.assertEqual(detail["commentCount"], 1)

    def test_text_limit_is_100_characters(self):
        client = self.verified_client("cm_b")
        ok = client.post(
            self.comments_url(self.dish_a.id), {"text": "好" * 100}, format="json"
        )
        self.assertEqual(ok.status_code, 201, ok.content)

        too_long = client.post(
            self.comments_url(self.dish_b.id), {"text": "好" * 101}, format="json"
        )
        self.assertEqual(too_long.status_code, 400)
        self.assertEqual(too_long.json()["code"], "INVALID_DATA")
        self.assertIn("100", too_long.json()["message"])

    def test_blank_comment_rejected(self):
        client = self.verified_client("cm_c")
        response = client.post(self.comments_url(self.dish_a.id), {"text": "   "}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "INVALID_DATA")

    def test_image_only_comment_is_allowed(self):
        """只配一张图、不写字也算一条评论；图片走 base64 落盘。"""
        import base64
        import tempfile
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        Image.new("RGB", (8, 8), (200, 120, 60)).save(buf, "JPEG")
        data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()

        client = self.verified_client("cm_d")
        with tempfile.TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            response = client.post(
                self.comments_url(self.dish_a.id), {"image": data_url}, format="json"
            )
            self.assertEqual(response.status_code, 201, response.content)
            comment = response.json()["data"]["comment"]
            self.assertEqual(comment["text"], "")
            self.assertTrue(comment["image"].startswith("http"))
            self.assertIn("/media/comments/", comment["image"])

    def test_muted_user_blocked(self):
        client = self.verified_client("cm_e", "20230002", "李同学", "外国语学院")
        user = User.objects.get(username="cm_e")
        user.status = User.Status.MUTED
        user.ban_until = timezone.now() + timedelta(days=1)
        user.save(update_fields=["status", "ban_until"])

        response = client.post(
            self.comments_url(self.dish_a.id), {"text": "禁言还能发吗"}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "BANNED")

    def test_unknown_dish_returns_404(self):
        client = self.verified_client("cm_f")
        self.assertEqual(APIClient().get(self.comments_url(999999)).status_code, 404)
        self.assertEqual(APIClient().get(self.detail_url(999999)).status_code, 404)
        self.assertEqual(
            client.post(self.comments_url(999999), {"text": "hi"}, format="json").status_code, 404
        )