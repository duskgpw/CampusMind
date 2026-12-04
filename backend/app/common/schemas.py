"""统一响应包络与分页结构（design.md C-ENVELOPE@1，格式见 API_SPECIFICATION.md §1.2）。

所有非 SSE 接口统一返回 {"code","message","data","request_id"}；
业务模块只 raise exceptions 中的异常类，不自行构造包络。
"""

from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    code: str = "OK"
    message: str = "操作成功"
    data: T | None = None
    request_id: str | None = None


class PageData(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int