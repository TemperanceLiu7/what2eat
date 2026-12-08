"""``python manage.py bootstrap`` —— 云端首次启动的一键初始化（幂等，可重复执行）。

免费档没有 Shell / 一次性任务，`migrate` 之后没有任何入口再补数据，
所以把「演示数据 + 真实学籍 + 后台账号」收敛成一个命令，挂到启动命令里：

    python manage.py migrate --no-input && python manage.py bootstrap && gunicorn ...

做的事：
1. 调 ``seed``：18 个档口 / 19 道菜（按名字 upsert，重复执行不产生脏数据）
   并清掉历史遗留的假学籍（张同学 20230001 / 李同学 20230002 / 王同学 20230003）
2. 调 ``import_students`` 导入 ``data/students.csv``：真实班级学籍白名单
   （seed 里那 3 条是演示用的占位账号，真实同学注册要靠这一步）
3. 按环境变量建后台账号（未设置 ``ADMIN_PASSWORD`` 就跳过，避免线上出现默认弱口令）

环境变量：
    ADMIN_USERNAME   后台账号名，默认 admin
    ADMIN_PASSWORD   后台密码；为空则跳过创建
"""
from __future__ import annotations

import os
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.models import User

# 真实学籍表（学号,姓名,班级,学院）；文件不在就跳过，不影响部署。
# 容器里的工作目录不一定是 backend/，这里按几个候选位置找。
CSV_CANDIDATES = (
    Path(settings.BASE_DIR) / "data" / "students.csv",
    Path(settings.BASE_DIR).parent / "backend" / "data" / "students.csv",
    Path.cwd() / "data" / "students.csv",
    Path.cwd() / "backend" / "data" / "students.csv",
)


def _find_students_csv() -> Path | None:
    for candidate in CSV_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


class Command(BaseCommand):
    help = "初始化演示数据、真实学籍与后台账号（幂等，供云端部署时自动执行）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-admin",
            action="store_true",
            help="只补演示数据，不创建后台账号",
        )
        parser.add_argument(
            "--skip-seed",
            action="store_true",
            help="只处理后台账号，不导入演示数据",
        )
        parser.add_argument(
            "--skip-students",
            action="store_true",
            help="跳过 data/students.csv（真实学籍）导入",
        )

    def handle(self, *args, **options):
        if not options["skip_seed"]:
            self.stdout.write(self.style.MIGRATE_HEADING("[1/3] 导入演示数据"))
            call_command("seed", stdout=self.stdout, stderr=self.stderr)
            self._prune_demo_roster()
        else:
            self.stdout.write("跳过演示数据")

        self._import_students(skip=options["skip_students"])

        if options["skip_admin"]:
            return

        self.stdout.write(self.style.MIGRATE_HEADING("[3/3] 后台账号"))
        username = (os.environ.get("ADMIN_USERNAME") or "admin").strip()
        password = os.environ.get("ADMIN_PASSWORD") or ""

        existing = User.objects.filter(username=username).first()
        if existing:
            # 安全：同名账号如果本来不是超管，可能是学生自己注册的，不能静默提权，
            # 否则任何知道这个名字的人都能靠一次部署拿到后台权限。
            if not existing.is_superuser:
                self.stdout.write(
                    self.style.WARNING(
                        f"  已存在普通账号 {username}，跳过提权。"
                        "如果它就是后台账号，请手动把 is_staff / is_superuser 置 True 并重设密码。"
                    )
                )
                return

            # 已经是超管：只补 is_staff，不改密码（避免每次部署把人工改过的密码冲掉）
            if not existing.is_staff:
                existing.is_staff = True
                existing.save(update_fields=["is_staff"])
                self.stdout.write(f"  已存在后台账号 {username}，补齐 is_staff")
            else:
                self.stdout.write(f"  已存在后台账号 {username}，跳过")
            return

        if not password:
            self.stdout.write(
                self.style.WARNING(
                    f"  未设置 ADMIN_PASSWORD，跳过后台账号创建（需要后台时在环境变量里补上）"
                )
            )
            return

        User.objects.create_superuser(
            username=username,
            password=password,
            email=os.environ.get("ADMIN_EMAIL", ""),
            name="管理员",
            role=User.Role.ADMIN,
        )
        self.stdout.write(self.style.SUCCESS(f"  已创建后台账号 {username}"))

    # ------------------------------------------------------------------
    def _prune_demo_roster(self) -> None:
        """清掉历史遗留的假学籍占位账号（2023000x 这一批）。

        真实学籍（``roster_2024141xxxxxx``）不受影响；已经被真人账号绑定的学号
        不会留下占位行，所以这里只删无用占位。
        """
        from core.management.commands.seed import ROSTER

        keep = {item["student_id"] for item in ROSTER}
        stale = User.objects.filter(username__startswith="roster_2023000").exclude(
            student_id__in=keep
        )
        names = list(stale.values_list("student_id", "name"))
        if not names:
            return
        deleted, _ = stale.delete()
        detail = "、".join(f"{sid}({name})" for sid, name in names)
        self.stdout.write(self.style.WARNING(f"  清理历史假学籍 {deleted} 条：{detail}"))

    # ------------------------------------------------------------------
    def _import_students(self, skip: bool) -> None:
        """导入真实学籍白名单（幂等：已存在的学号不会重复建）。"""
        if skip:
            self.stdout.write("跳过真实学籍")
            return

        self.stdout.write(self.style.MIGRATE_HEADING("[2/3] 导入真实学籍"))
        csv_path = _find_students_csv()
        if csv_path is None:
            self.stdout.write(
                self.style.WARNING(
                    "  没找到 students.csv，跳过（线上真实学号会核验不过）。"
                    f"找过这些位置：{', '.join(str(p) for p in CSV_CANDIDATES)}"
                )
            )
            return
        self.stdout.write(f"  使用 {csv_path}")

        try:
            call_command(
                "import_students",
                str(csv_path),
                stdout=self.stdout,
                stderr=self.stderr,
            )
        except Exception as exc:  # 学籍导入失败不该拖垮整个启动流程
            self.stdout.write(self.style.ERROR(f"  学籍导入失败：{exc}"))

        total = User.objects.filter(username__startswith="roster_").count()
        self.stdout.write(f"  当前库中学籍 {total} 条")
