from django.urls import path

from . import agreement_views, student_views, views

app_name = "fees"

urlpatterns = [
    path("setup/", views.SetupView.as_view(), name="setup"),
    path("setup/kinds/new/", views.HeadEditView.as_view(), name="head_create"),
    path("setup/kinds/<int:pk>/edit/", views.HeadEditView.as_view(), name="head_edit"),
    path("setup/plans/new/", views.PlanCreateView.as_view(), name="plan_create"),
    path("setup/plans/<int:pk>/", views.PlanEditView.as_view(), name="plan"),
    path("setup/<int:year>/class/<int:school_class>/", views.RatesView.as_view(), name="rates"),
    path("setup/<int:year>/class/<int:school_class>/takes/<int:head>/", views.OptionalView.as_view(), name="optional"),
    path("setup/fees/<int:pk>/correct/", views.CorrectView.as_view(), name="correct"),
    path("setup/copy/", views.CopyView.as_view(), name="copy"),
    path("setup/charges/", views.ChargeView.as_view(), name="charge"),
    path("setup/<int:year>/late-fine/", student_views.LateFineRuleView.as_view(), name="late_fine_rule"),
    path("due/", student_views.DueListView.as_view(), name="due"),
    path("concessions/", student_views.ConcessionListView.as_view(), name="concessions"),
    path("concessions/<int:pk>/decide/", student_views.ConcessionDecideView.as_view(), name="concession_decide"),
    path("concessions/<int:pk>/end/", student_views.ConcessionEndView.as_view(), name="concession_end"),
    path("agreed/", agreement_views.AgreedListView.as_view(), name="agreed_list"),
    path("agreed/<int:pk>/decide/", agreement_views.DecideView.as_view(), name="agreement_decide"),
    path("setup/agreed-fees/", agreement_views.RuleView.as_view(), name="agreed_rule"),
    path("student/<int:pk>/agree/", agreement_views.AgreeView.as_view(), name="agree"),
    path("late-fines/", student_views.LateFinesView.as_view(), name="late_fines"),
    path("student/<int:pk>/statement/", student_views.StatementView.as_view(), name="statement"),
    path("student/<int:pk>/concession/", student_views.ConcessionAskView.as_view(), name="concession_ask"),
    path("student/<int:pk>/cancel/", student_views.CancelView.as_view(), name="cancel"),
    path("student/<int:pk>/add/", student_views.AddMissedView.as_view(), name="add_missed"),
]
