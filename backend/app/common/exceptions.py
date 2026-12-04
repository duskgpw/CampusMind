"""统一业务异常体系（design.md C-ENVELOPE@1）。

业务模块直接 raise 这些异常，由 main.py 全局异常处理器转换为标准包络；
不得在模块内自行构造响应包络。错误码与 HTTP 状态映射见 API_SPECIFICATION.md §1.3。
"""


class AppError(Exception):
    """业务异常基类：code=业务错误码，http_status=HTTP 状态，message=可安全展示的文案。"""

    code: str = "INTERNAL_ERROR"
    http_status: int = 500

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        http_status: int | None = None,
    ) -> None:
        self.message = message or self.code
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        super().__init__(self.message)


class BadRequestError(AppError):
    code = "BAD_REQUEST"
    http_status = 400


class UnauthorizedError(AppError):
    code = "UNAUTHORIZED"
    http_status = 401


class TokenRevokedError(AppError):
    code = "TOKEN_REVOKED"
    http_status = 401


class ForbiddenError(AppError):
    code = "FORBIDDEN"
    http_status = 403


class NotFoundError(AppError):
    code = "NOT_FOUND"
    http_status = 404


class FileTooLargeError(AppError):
    code = "FILE_TOO_LARGE"
    http_status = 413


class RateLimitedError(AppError):
    code = "RATE_LIMITED"
    http_status = 429


class QuotaExceededError(AppError):
    code = "QUOTA_EXCEEDED"
    http_status = 429


class AiProviderUnavailableError(AppError):
    code = "AI_PROVIDER_UNAVAILABLE"
    http_status = 503