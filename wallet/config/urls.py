from django.urls import path

from accounts import views

urlpatterns = [
    path("health", views.health),
    path("accounts/<uuid:account>", views.Account.as_view()),
    path("accounts/<uuid:account>/deposits", views.Deposits.as_view()),
    path("accounts/<uuid:account>/fault", views.FaultSwitch.as_view()),
]
