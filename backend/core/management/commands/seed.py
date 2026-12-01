"""``python manage.py seed`` —— 导入演示数据。

内容（与前端 ``src/data/db.js`` 的演示数据一致，方便前后端对照）：
- 6 个档口（3 食堂 + 1 饭店 + 1 外卖 + 1 夜市）
- 16 个菜品，每道菜带自己的口味/温度标签（微辣 / 偏甜 / 热乎的 …）
- 学籍不在这里导入：真实名单由 ``import_students`` 从 ``data/students.csv`` 导入

标签是菜品自己的字段，不写在菜名里：「麻辣香锅（微辣）」这种旧名字会被
顺手改名成「麻辣香锅」+ 标签「微辣」。

用法::

    python manage.py seed                # 幂等导入，已存在的不动
    python manage.py seed --reset        # 先清掉演示档口/菜品/学籍再导入
    python manage.py seed --admin        # 额外建一个后台账号 admin / admin123456

注意：``--reset`` 只删除本命令自己造的数据（按名字匹配），不会碰真实用户内容。
"""
from __future__ import annotations

import os

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Dish, DishTag, Shop, User

# 标签表：name / kind / sort
# 一级（category）：美食 / 奶茶 / 甜点 —— 每道菜必须有一个；摇一摇先选它
# 二级（taste / temp）：微辣 / 偏甜 / 热乎的 —— 可以没有；只有选「美食」才出现
TAGS: list[dict] = [
    {"name": "美食", "kind": DishTag.Kind.CATEGORY, "sort": 1},
    {"name": "奶茶", "kind": DishTag.Kind.CATEGORY, "sort": 2},
    {"name": "甜点", "kind": DishTag.Kind.CATEGORY, "sort": 3},
    {"name": "微辣", "kind": DishTag.Kind.TASTE, "sort": 110},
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
SHOPS: list[dict] = [
    {"name": "一食堂·三层小炒", "type": Shop.Type.CANTEEN, "location": "东区一食堂 3F"},
    {"name": "二食堂·麻辣香锅", "type": Shop.Type.CANTEEN, "location": "西区二食堂 2F"},
    {"name": "三食堂·兰州拉面", "type": Shop.Type.CANTEEN, "location": "南区三食堂 1F"},
    {"name": "西门鸡公煲", "type": Shop.Type.RESTAURANT, "location": "西门美食街"},
    {"name": "阿铭烤肉饭", "type": Shop.Type.TAKEOUT, "location": "外卖 · 约 30 分钟"},
    {"name": "小摊·烤冷面", "type": Shop.Type.NIGHT, "location": "北门小摊 18:00-23:00"},
    {"name": "三食堂·奶茶铺", "type": Shop.Type.CANTEEN, "location": "南区三食堂 1F"},
    {"name": "西门·甜点屋", "type": Shop.Type.RESTAURANT, "location": "西门美食街"},
]

# shop 用 SHOPS 下标；字段名对齐 Dish 模型；tags 是菜品自己的口味/温度标签
# 标签只标在菜上，不写进 name：需要「微辣」就给 tags 加「微辣」。
DISHES: list[dict] = [
    {"shop": 0, "name": "鱼香肉丝盖饭", "price": "12.00", "category": "盖饭",
     "description": "微辣，下饭神器", "likes": 36, "favorites": 12,
     "tags": ["微辣", "热乎的"]},
    {"shop": 0, "name": "番茄炒蛋盖饭", "price": "10.00", "category": "盖饭",
     "description": "酸甜口，永远不会错", "likes": 28, "favorites": 9,
     "tags": ["偏甜", "热乎的"]},
    {"shop": 0, "name": "糖醋里脊", "price": "16.00", "category": "热菜",
     "description": "外酥里嫩，配米饭", "likes": 41, "favorites": 15,
     "tags": ["偏甜", "热乎的"]},
    {"shop": 0, "name": "手工水饺（12 只）", "price": "14.00", "category": "面食",
     "description": "白菜猪肉，现包", "likes": 25, "favorites": 6,
     "tags": ["清淡", "热乎的"]},
    {"shop": 1, "name": "麻辣香锅", "price": "18.00", "category": "香锅",
     "description": "自选配菜，微辣起步也能加辣", "likes": 52, "favorites": 21,
     "tags": ["微辣", "热乎的"], "renamed_from": ["麻辣香锅（微辣）"]},
    {"shop": 1, "name": "冒菜", "price": "15.00", "category": "冒菜",
     "description": "一个人的火锅", "likes": 33, "favorites": 10,
     "tags": ["中辣", "热乎的"]},
    {"shop": 2, "name": "牛肉拉面", "price": "13.00", "category": "面食",
     "description": "一清二白三红四绿", "likes": 47, "favorites": 14,
     "tags": ["偏咸", "热乎的"]},
    {"shop": 2, "name": "干拌面", "price": "11.00", "category": "面食",
     "description": "加个蛋更香", "likes": 22, "favorites": 6,
     "tags": ["偏咸", "热乎的"]},
    {"shop": 3, "name": "鸡公煲（小份）", "price": "38.00", "category": "火锅",
     "description": "两人份，越煮越入味", "likes": 29, "favorites": 17,
     "tags": ["微辣", "热乎的"]},
    {"shop": 3, "name": "干锅花菜", "price": "22.00", "category": "热菜",
     "description": "配米饭一流", "likes": 18, "favorites": 5,
     "tags": ["微辣", "热乎的"]},
    {"shop": 4, "name": "烤肉饭 + 温泉蛋", "price": "19.00", "category": "快餐",
     "description": "招牌，酱汁给得足", "likes": 63, "favorites": 25,
     "tags": ["偏甜", "热乎的"]},
    {"shop": 4, "name": "照烧鸡腿饭", "price": "18.00", "category": "快餐",
     "description": "甜口，适合不想吃辣", "likes": 44, "favorites": 13,
     "tags": ["偏甜", "热乎的"]},
    {"shop": 4, "name": "咖喱牛肉饭", "price": "22.00", "category": "快餐",
     "description": "微辣，咖喱浓", "likes": 31, "favorites": 8,
     "tags": ["微辣", "热乎的"]},
    {"shop": 5, "name": "烤冷面（加蛋加肠）", "price": "9.00", "category": "小吃",
     "description": "小摊顶流，排队 5 分钟", "likes": 58, "favorites": 19,
     "tags": ["偏咸", "热乎的"]},
    {"shop": 5, "name": "铁板鱿鱼", "price": "15.00", "category": "小吃",
     "description": "现烤，加辣更香", "likes": 26, "favorites": 7,
     "tags": ["中辣", "热乎的"]},
    {"shop": 5, "name": "炸串拼盘", "price": "12.00", "category": "小吃",
     "description": "十串任选", "likes": 34, "favorites": 11,
     "tags": ["中辣", "热乎的"]},
    # 奶茶 / 甜点：只带一级标签，二级标签留空（这类不看口味，所以不弹二级框）
    {"shop": 6, "name": "珍珠奶茶", "price": "9.00", "category": "饮品",
     "description": "三分糖，加珍珠", "likes": 61, "favorites": 23,
     "group": "奶茶", "tags": []},
    {"shop": 6, "name": "杨枝甘露", "price": "14.00", "category": "饮品",
     "description": "芒果西柚，冰的", "likes": 45, "favorites": 26,
     "group": "奶茶", "tags": []},
    {"shop": 6, "name": "柠檬茶", "price": "8.00", "category": "饮品",
     "description": "手打柠檬，微酸", "likes": 39, "favorites": 14,
     "group": "奶茶", "tags": []},
    {"shop": 7, "name": "提拉米苏", "price": "15.00", "category": "甜点",
     "description": "常温现切，配咖啡", "likes": 42, "favorites": 20,
     "group": "甜点", "tags": []},
    {"shop": 7, "name": "蛋挞", "price": "6.00", "category": "甜点",
     "description": "现烤，趁热吃", "likes": 37, "favorites": 12,
     "group": "甜点", "tags": []},
]

# 学籍名单：学号 + 姓名 + 学院，三重核验的数据源
# 不内置任何假学籍：学籍只有一条来源——``data/students.csv``（``import_students`` 导入）。
# 想临时造测试学号，请用 ``import_students`` 或直接在后台建。
ROSTER: list[dict] = []

DEMO_ADMIN_USERNAME = "admin"
DEMO_ADMIN_PASSWORD = os.environ.get("DEMO_ADMIN_PASSWORD", "admin123456")


class Command(BaseCommand):
    help = "导入演示数据：6 个档口 + 16 个菜品（学籍由 import_students 负责）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="先删除本命令导入过的档口/菜品/学籍占位账号，再重新导入",
        )
        parser.add_argument(
            "--admin",
            action="store_true",
            help=f"额外创建后台账号 {DEMO_ADMIN_USERNAME}（密码见 DEMO_ADMIN_PASSWORD）",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            self._reset()

        shops, shop_created = self._seed_shops()
        tag_map = self._seed_tags()
        dish_created, dish_updated, tagged_count = self._seed_dishes(shops, tag_map)
        roster_created = self._seed_roster()

        if options["admin"]:
            self._seed_admin()

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("演示数据导入完成"))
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
    def _reset(self) -> None:
        shop_names = [item["name"] for item in SHOPS]
        dish_names = [item["name"] for item in DISHES]
        for item in DISHES:  # 老名字也一起清，避免残留改名前的重复菜
            dish_names.extend(item.get("renamed_from", []))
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
            self.style.WARNING(f"已清理演示数据（档口 {len(shop_names)} / 菜品 {len(dish_names)} / 学籍 {removed}）")
        )

    def _seed_shops(self) -> tuple[dict[int, Shop], int]:
        result: dict[int, Shop] = {}
        created_count = 0
        for index, item in enumerate(SHOPS):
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
            result[index] = shop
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

    def _seed_dishes(self, shops: dict[int, Shop], tags: dict[str, DishTag]) -> tuple[int, int, int]:
        created = updated = tagged = 0
        for item in DISHES:
            shop = shops[item["shop"]]
            dish = Dish.objects.filter(shop=shop, name=item["name"]).first()
            if dish is None:
                # 老数据把口味写进了菜名（如「麻辣香锅（微辣）」）：就地改名，不新建重复菜
                for old_name in item.get("renamed_from", []):
                    legacy = Dish.objects.filter(shop=shop, name=old_name).first()
                    if legacy is not None:
                        legacy.name = item["name"]
                        legacy.save(update_fields=["name"])
                        dish = legacy
                        break

            if dish is None:
                dish = Dish.objects.create(
                    shop=shop,
                    name=item["name"],
                    price=item["price"],
                    category=item["category"],
                    description=item["description"],
                    likes=item["likes"],
                    favorites=item["favorites"],
                )
                created += 1
            else:
                updated += 1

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
