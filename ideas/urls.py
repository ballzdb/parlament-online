from django.urls import path

from . import views, feed_views

app_name = 'ideas'

urlpatterns = [
    path('feed/', feed_views.feed_list, name='feed'),
    path('feed/manage/', feed_views.feed_manage, name='feed_manage'),
    path('feed/create/', feed_views.feed_edit, name='feed_create'),
    path('feed/<int:pk>/', feed_views.feed_detail, name='feed_detail'),
    path('feed/<int:pk>/edit/', feed_views.feed_edit, name='feed_edit'),
    path('feed/<int:pk>/review/', feed_views.feed_review, name='feed_review'),
    path('feed/<int:pk>/delete/', feed_views.feed_delete, name='feed_delete'),
    path('feed/photo/<int:pk>/', feed_views.feed_photo, name='feed_photo'),
    path('', views.idea_list, name='list'),
    path('create/', views.idea_create, name='create'),
    path('events/', views.event_list, name='events'),
    path('events/create/', views.event_create, name='event_create_standalone'),
    path('events/<int:pk>/', views.event_detail, name='event_detail'),
    path('events/<int:event_pk>/media/add/', feed_views.feed_edit, name='event_media_add'),
    path('events/<int:pk>/edit/', views.event_edit, name='event_edit'),
    path('events/<int:pk>/delete/', views.event_delete, name='event_delete'),
    path('<int:pk>/delete/', views.idea_delete, name='delete'),
    path('<int:pk>/event/', views.event_create, name='event_create'),
    path('<int:pk>/', views.idea_detail, name='detail'),
]
