from django.urls import path
from django.conf import settings
from django.conf.urls.static import static
from .views import download_expenditure_report, expenditures_view


urlpatterns = [
    path('data/', expenditures_view, name='generate-data'),
    path('download/', download_expenditure_report, name='download-expenditure-report'),
    #path('yields/', yield_view, name='yields'),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
