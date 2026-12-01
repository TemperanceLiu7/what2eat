"""API 路由：与前端契约（``what2eat/src/api/README.md``）逐条对应。

    POST   /api/auth/register/           注册
    POST   /api/auth/token/              登录，返回 access/refresh
    POST   /api/auth/token/refresh/      刷新
    POST   /api/auth/bind-student/       学号 + 姓名 + 学院 三重核验
    GET    /api/dishes/random/?source=&tag=  加权随机（tag 硬过滤，排除最近 4 条打卡）
    GET    /api/dishes/tags/             可选标签（只列有菜的）
    GET    /api/dishes/                  分页列表（支持 source / tag / 搜索）
    GET    /api/dishes/{id}/             菜品详情（详情页用）
    GET    /api/dishes/{id}/comments/    评论列表（免登录可看）
    POST   /api/dishes/{id}/comments/    发表评论（与打卡同规格：已核验 + 未禁言）
    POST   /api/checkins/                发布打卡
    GET    /api/checkins/                分页列表
    POST   /api/likes/toggle/            点赞 / 取消
    POST   /api/favorites/toggle/        收藏 / 取消
    GET    /api/favorites/               我的收藏
    POST   /api/reports/                 举报
    POST   /api/votes/                   发起投票
    POST   /api/votes/{id}/cast/         投票（事务 + 唯一约束 + 过半结算）
    GET    /api/votes/                   列表
"""
from django.urls import path

from . import views

app_name = "api"

urlpatterns = [
    # 运维
    path("health/", views.HealthView.as_view(), name="health"),
    # 认证
    path("auth/register/", views.RegisterView.as_view(), name="register"),
    path("auth/token/", views.LoginView.as_view(), name="token"),
    path("auth/token/refresh/", views.TokenRefreshView.as_view(), name="token-refresh"),
    path("auth/bind-student/", views.BindStudentView.as_view(), name="bind-student"),
    # 菜品
    path("dishes/random/", views.RandomDishView.as_view(), name="dish-random"),
    path("dishes/tags/", views.DishTagListView.as_view(), name="dish-tags"),
    path("dishes/", views.DishListView.as_view(), name="dish-list"),
    path("dishes/<int:pk>/", views.DishDetailView.as_view(), name="dish-detail"),
    path(
        "dishes/<int:pk>/comments/",
        views.DishCommentListCreateView.as_view(),
        name="dish-comments",
    ),
    # 打卡
    path("checkins/", views.CheckinListCreateView.as_view(), name="checkin-list"),
    path("checkins/<int:pk>/", views.CheckinDetailView.as_view(), name="checkin-detail"),
    # 点赞 / 收藏
    path("likes/toggle/", views.ToggleLikeView.as_view(), name="like-toggle"),
    path("favorites/toggle/", views.ToggleFavoriteView.as_view(), name="favorite-toggle"),
    path("favorites/", views.FavoriteListView.as_view(), name="favorite-list"),
    # 举报
    path("reports/", views.ReportCreateView.as_view(), name="report-create"),
    # 投票
    path("votes/", views.VoteListCreateView.as_view(), name="vote-list"),
    path("votes/<int:pk>/cast/", views.CastVoteView.as_view(), name="vote-cast"),
    path("votes/<int:pk>/review/", views.ReviewVoteView.as_view(), name="vote-review"),
    # 个人板块
    path("recognize/", views.RecognizeView.as_view(), name="recognize"),
    path("preferences/", views.PreferencesView.as_view(), name="preferences"),
    # 图片（存数据库，由这个接口读出来）
    path("media/<path:name>", views.MediaView.as_view(), name="media"),
]
