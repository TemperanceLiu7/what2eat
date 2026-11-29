"""把上传的图片存进数据库的存储后端。

云平台（Railway / Render 等）的文件系统是临时的：重新部署即清空，
之前上传的打卡图片全部变成裂图。没有对象存储时，把图片字节写进
数据库是最省事的持久化方案——换服务器、重新部署都不丢。

``ImageField`` 仍然照常工作，只是 ``_save`` 落库、``url`` 指向
``/api/media/<name>``，由 :class:`core.views.MediaView` 读出来返回。
"""
from __future__ import annotations

import mimetypes
from io import BytesIO

from django.conf import settings
from django.core.files.base import File
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


def _normalize(name: str) -> str:
    """Windows 上 upload_to 可能生成反斜杠路径，统一成 URL 友好的 /。"""
    return str(name).replace("\\", "/")


@deconstructible
class DatabaseStorage(Storage):
    """数据库存储：内容写 ``media_blobs`` 表。"""

    def _open(self, name, mode="rb"):
        from .models import MediaBlob

        name = _normalize(name)
        blob = MediaBlob.objects.filter(name=name).first()
        if blob is None:
            raise FileNotFoundError(name)
        return File(BytesIO(bytes(blob.data)), name=name)

    def _save(self, name, content):
        from .models import MediaBlob

        name = _normalize(name)

        if hasattr(content, "seek"):
            content.seek(0)
        data = content.read()
        if isinstance(data, str):  # 极端情况：文本内容
            data = data.encode()

        content_type = (
            mimetypes.guess_type(name)[0] or "image/jpeg"
        )
        MediaBlob.objects.update_or_create(
            name=name,
            defaults={"data": data, "size": len(data), "content_type": content_type},
        )
        return name

    def exists(self, name):
        from .models import MediaBlob

        return MediaBlob.objects.filter(name=_normalize(name)).exists()

    def delete(self, name):
        from .models import MediaBlob

        MediaBlob.objects.filter(name=_normalize(name)).delete()

    def size(self, name):
        from .models import MediaBlob

        blob = MediaBlob.objects.filter(name=_normalize(name)).first()
        return blob.size if blob else 0

    def url(self, name):
        return f"{settings.MEDIA_URL}{_normalize(name)}"

    def get_available_name(self, name, max_length=None):
        # 文件名带 uuid，本来就唯一，不需要再改名
        return name

    def path(self, name):  # pragma: no cover - 数据库存储没有真实路径
        raise NotImplementedError("图片存在数据库里，没有文件系统路径")
