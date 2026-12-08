# 一次性清理：把菜品清单换成「18 道菜 / 17 个档口」之前留下的老数据删掉。
#
# 为什么用 migration 而不是 `seed --wipe`：
#   线上是 Railway + PostgreSQL，没有 Shell，也没有一次性任务入口，能自动跑的命令
#   只有启动链里的 `migrate` 和 `bootstrap`；而 `bootstrap` 调的是不带 --wipe 的
#   `seed`（按菜名 upsert），老菜品不会被顺手删掉，会和新菜品一起留在库里。
#   迁移天然只执行一次，且只针对下面这份写死的旧清单，不会误伤之后从后台新加的菜。
#
# 影响面：
#   - 打卡记录不受影响（Checkin.dish 是 SET_NULL，菜名还留在 dish_name 里）
#   - 挂在被删菜品上的点赞 / 收藏 / 举报一并清掉，避免列表里出现幽灵条目
#   - 菜品图片（MediaBlob 里 dishes/ 前缀、且没有菜再引用）一起删

from django.db import migrations

LEGACY_DISHES = [
    "烤肉饭 + 温泉蛋",
    "烤冷面（加蛋加肠）",
    "麻辣香锅（微辣）",
    "牛肉拉面",
    "照烧鸡腿饭",
    "糖醋里脊",
    "鱼香肉丝盖饭",
    "炸串拼盘",
    "冒菜",
    "咖喱牛肉饭",
    "鸡公煲（小份）",
    "番茄炒蛋盖饭",
    "铁板鱿鱼",
    "手工水饺（12 只）",
    "干拌面",
    "干锅花菜",
]

LEGACY_SHOPS = [
    "阿铭烤肉饭",
    "小摊·烤冷面",
    "二食堂·麻辣香锅",
    "三食堂·兰州拉面",
    "西门鸡公煲",
    "一食堂·三层小炒",
]


def purge_legacy(apps, schema_editor):
    Dish = apps.get_model("core", "Dish")
    Shop = apps.get_model("core", "Shop")
    Like = apps.get_model("core", "Like")
    Favorite = apps.get_model("core", "Favorite")
    Report = apps.get_model("core", "Report")
    MediaBlob = apps.get_model("core", "MediaBlob")

    dish_ids = list(Dish.objects.filter(name__in=LEGACY_DISHES).values_list("id", flat=True))
    blob_names = list(
        Dish.objects.filter(id__in=dish_ids)
        .exclude(image="")
        .exclude(image__isnull=True)
        .values_list("image", flat=True)
    )

    if dish_ids:
        for model in (Like, Favorite, Report):
            model.objects.filter(target_type="dish", target_id__in=dish_ids).delete()
        Dish.objects.filter(id__in=dish_ids).delete()

    Shop.objects.filter(name__in=LEGACY_SHOPS).delete()

    if blob_names:
        MediaBlob.objects.filter(name__in=blob_names).delete()

    # dishes/ 前缀但已经没人引用的图片也清掉（旧清单的图不会再有菜指向）
    keep = set(Dish.objects.exclude(image="").exclude(image__isnull=True).values_list("image", flat=True))
    stale = [
        name
        for name in MediaBlob.objects.filter(name__startswith="dishes/").values_list("name", flat=True)
        if name not in keep
    ]
    if stale:
        MediaBlob.objects.filter(name__in=stale).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_dish_tags_and_comments"),
    ]

    operations = [
        migrations.RunPython(purge_legacy, migrations.RunPython.noop),
    ]