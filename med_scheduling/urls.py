from django.urls import path

from . import views

app_name = "med_scheduling"
urlpatterns = [
    path("", views.home, name="home"),
    path("day/", views.day_view, name="day"),
    path("book/", views.book_view, name="book"),
    path("reception/", views.reception_view, name="reception"),
    path("waitlist/", views.waitlist_view, name="waitlist"),
    path("returns/", views.returns_view, name="returns"),
    path("returns/<uuid:request_id>/dismiss/", views.return_dismiss, name="return-dismiss"),
    path("waitlist/<uuid:entry_id>/cancel/", views.waitlist_cancel, name="waitlist-cancel"),
    path("settings/", views.settings_view, name="settings"),
    path("settings/types/<uuid:type_id>/", views.type_edit_view, name="type-edit"),
    path("settings/professionals/<uuid:professional_id>/", views.professional_edit_view, name="professional-edit"),
    path("settings/rooms/<uuid:room_id>/", views.room_edit_view, name="room-edit"),
    path("setup/", views.setup_view, name="setup"),
    # The card of Configurações → Apps (#182): the core guards this entry with apps.manage, the page it
    # leads to keeps its own authorization and the app's activation, so declaring the screen changes no page.
    path("screens/practice/", views.practice_screen, name="screen_practice"),
    path("schedules/", views.schedules_view, name="schedules"),
    path("calendars/<uuid:calendar_id>/subscribe/", views.calendar_subscribe, name="calendar-subscribe"),
    # The page of a schedule in sub-tabs (#138): the grid at the schedule's own address, then each other tab.
    path("schedules/<uuid:schedule_id>/", views.schedule_view, name="schedule"),
    path("schedules/<uuid:schedule_id>/days/", views.schedule_days_view, name="schedule-days"),
    path("schedules/<uuid:schedule_id>/types/", views.schedule_types_view, name="schedule-types"),
    path("schedules/<uuid:schedule_id>/week/", views.week_view, name="week"),
    path("schedules/<uuid:schedule_id>/day/", views.day_exception_view, name="day-exception"),
    path("schedules/<uuid:schedule_id>/online/", views.schedule_online, name="schedule-online"),
    path("schedules/<uuid:schedule_id>/access/", views.schedule_access_view, name="schedule-access"),
    path("schedules/<uuid:schedule_id>/queue/<str:day>/", views.queue_view, name="queue"),
    path("schedules/<uuid:schedule_id>/periods/<uuid:rule_id>/", views.period_edit_view, name="period-edit"),
    path("schedules/<uuid:schedule_id>/periods/<uuid:rule_id>/remove/", views.period_remove, name="period-remove"),
    path("schedules/<uuid:schedule_id>/blocks/<uuid:block_id>/remove/", views.block_remove, name="block-remove"),
    path("appointments/<uuid:appointment_id>/", views.appointment_view, name="appointment"),
    path("appointments/<uuid:appointment_id>/reschedule/", views.appointment_reschedule, name="reschedule"),
    path("appointments/<uuid:appointment_id>/cancel/", views.appointment_cancel, name="cancel"),
    # Before the transitions: the arrival takes the priority mark, and the mark has a page of its own.
    path("appointments/<uuid:appointment_id>/check_in/", views.appointment_check_in, name="check-in"),
    path("appointments/<uuid:appointment_id>/undo_check_in/", views.appointment_undo_check_in, name="undo-check-in"),
    path("appointments/<uuid:appointment_id>/priority/", views.appointment_priority, name="priority"),
    path("appointments/<uuid:appointment_id>/modality/", views.appointment_modality, name="modality"),
    path("appointments/<uuid:appointment_id>/<slug:name>/", views.appointment_transition, name="transition"),
    path("patients/<uuid:patient_id>/", views.patient_section, name="patient_section"),
]
