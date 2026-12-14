from django.contrib.auth.views import (
    LogoutView, 
    PasswordChangeView, 
    PasswordChangeDoneView,
    PasswordResetView,
    PasswordResetDoneView,
    PasswordResetConfirmView,
    PasswordResetCompleteView
)
from django.conf import settings
from django.urls import path
from django.views.generic import TemplateView

from .forms import LaborHubPasswordResetForm
from .cm_webhook import cm_webhook
from .views import ProfileView, EditProfileView, CustomLoginView, ApplicationSubmittedView, ResearcherApplicationView, \
    StudentApplicationView, SettingsView, newsletter_unsubscribe, alerts_unsubscribe, AdviseeApplicationsView, \
    advisee_approve, advisee_reject, advisee_paper, advisee_undo_reject, \
    newsletter_subscribe, newsletter_confirm

urlpatterns = [
    path('profile/', ProfileView.as_view(), name='profile'),
    path('profile/<int:pk>/', ProfileView.as_view(), name='profile'),
    path('profile/edit/', EditProfileView.as_view(), name='edit_profile'),
    path('settings/', SettingsView.as_view(), name='settings'),
    path('accounts/advisees/', AdviseeApplicationsView.as_view(), name='advisee_applications'),
    path('accounts/advisees/papers/<int:pk>/', advisee_paper, name='advisee_paper'),
    path('accounts/advisees/<int:pk>/approve/', advisee_approve, name='advisee_approve'),
    path('accounts/advisees/<int:pk>/reject/', advisee_reject, name='advisee_reject'),
    path('accounts/advisees/<int:pk>/undo-reject/', advisee_undo_reject, name='advisee_undo_reject'),
    path('newsletter/subscribe/', newsletter_subscribe, name='newsletter_subscribe'),
    path('newsletter/confirm/<str:token>/', newsletter_confirm, name='newsletter_confirm'),
    path('cm/webhook/<str:secret>/', cm_webhook, name='cm_webhook'),
    path('accounts/newsletter/unsubscribe/<str:token>/', newsletter_unsubscribe, name='newsletter_unsubscribe'),
    # Links in emails sent before the rename still point here.
    path('accounts/digest/unsubscribe/<str:token>/', newsletter_unsubscribe),
    path('accounts/alerts/unsubscribe/<str:token>/', alerts_unsubscribe, name='alerts_unsubscribe'),
    path('accounts/membership/', TemplateView.as_view(template_name='accounts/apply_landing.html'), name='membership'),
    path('accounts/apply/researcher/', ResearcherApplicationView.as_view(), name='apply_researcher'),
    path('accounts/apply/student/', StudentApplicationView.as_view(), name='apply_student'),
    path('accounts/application-submitted', ApplicationSubmittedView.as_view(), name='application_submitted'),
    path('accounts/login/', CustomLoginView.as_view(), name='login'),
    path('accounts/logout/', LogoutView.as_view(), name='logout'),
    
    # Password management URLs
    path('accounts/password-change/', PasswordChangeView.as_view(template_name='registration/password_change.html'), name='password_change'),
    path('accounts/password-change/done/', PasswordChangeDoneView.as_view(template_name='registration/password_change_done.html'), name='password_change_done'),
    path('accounts/password-reset/', PasswordResetView.as_view(
        form_class=LaborHubPasswordResetForm,
        template_name='registration/password_reset.html',
        email_template_name='registration/password_reset_email.txt',
        subject_template_name='registration/password_reset_subject.txt',
        html_email_template_name='registration/password_reset_email.html',
        extra_email_context={'site_url': settings.SITE_URL.rstrip('/')},
    ), name='password_reset'),
    path('accounts/password-reset/done/', PasswordResetDoneView.as_view(template_name='registration/password_reset_done.html'), name='password_reset_done'),
    path('accounts/password-reset-confirm/<uidb64>/<token>/', PasswordResetConfirmView.as_view(template_name='registration/password_reset_confirm.html'), name='password_reset_confirm'),
    path('accounts/password-reset-complete/', PasswordResetCompleteView.as_view(template_name='registration/password_reset_complete.html'), name='password_reset_complete'),
]
