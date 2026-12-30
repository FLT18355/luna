"""luna 的错误类型。"""


class LunaError(Exception):
    """可以直接展示给用户的错误。"""


class CommandTimeout(LunaError):
    """后台查询命令执行超时。"""
