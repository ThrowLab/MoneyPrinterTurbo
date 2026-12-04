from fastapi import APIRouter, Request

# 路由元数据放在 APIRouter 上，使 /ping 装饰器保持单行：Runpod 部署时的
# 静态检查按单行 ``@router.get("/ping"...)`` 查找健康检查端点。
router = APIRouter(tags=["Health Check"])


@router.get("/ping", description="检查服务可用性", response_description="pong")
def ping(request: Request) -> str:
    return "pong"
