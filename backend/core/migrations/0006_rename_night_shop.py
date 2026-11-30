"""把「夜市」相关的店铺名 / 菜品描述改成「小摊」。

分类名称改了（见 serializers.SOURCE_LABELS），库里已有的店铺名不会自动跟着变，
这里做一次数据更新；找不到匹配时什么也不做，重复执行安全。
注意：Shop 没有 description 字段（只有 Dish 有）。
"""
from django.db import migrations


def rename_night(apps, schema_editor):
    Shop = apps.get_model("core", "Shop")
    Dish = apps.get_model("core", "Dish")

    Shop.objects.filter(name="夜市·烤冷面").update(
        name="小摊·烤冷面", location="北门小摊 18:00-23:00"
    )
    for shop in Shop.objects.filter(location__contains="夜市"):
        shop.location = shop.location.replace("夜市", "小摊")
        shop.save(update_fields=["location"])

    for dish in Dish.objects.filter(description__contains="夜市"):
        dish.description = dish.description.replace("夜市", "小摊")
        dish.save(update_fields=["description"])


def revert(apps, schema_editor):
    Shop = apps.get_model("core", "Shop")
    Shop.objects.filter(name="小摊·烤冷面").update(
        name="夜市·烤冷面", location="北门夜市 18:00-23:00"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0005_checkin_title"),
    ]

    operations = [
        migrations.RunPython(rename_night, revert),
    ]
