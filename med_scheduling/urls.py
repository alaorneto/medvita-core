from django.urls import path

from . import booking_views, reception_views, reschedule_views, views

app_name = "med_scheduling"
urlpatterns = [
    path("", views.home, name="home"),
    path("day/", views.day_view, name="day"),
    path("day/now/", views.day_now, name="day-now"),
    path("book/", booking_views.book_view, name="book"),
    path("reception/", reception_views.reception_view, name="reception"),
    path("waitlist/", views.waitlist_view, name="waitlist"),
    path("waitlist/new/", views.waitlist_new_view, name="waitlist-new"),
    path("returns/", views.returns_view, name="returns"),
    path("to-reschedule/", reschedule_views.to_reschedule_view, name="to-reschedule"),
    path("returns/<uuid:request_id>/dismiss/", views.return_dismiss, name="return-dismiss"),
    path("waitlist/<uuid:entry_id>/cancel/", views.waitlist_cancel, name="waitlist-cancel"),
    # Configurações › Agenda médica (#238, docs/interface.md): the manifest declares only "settings", which
    # the core guards with apps.manage and which leads to the first tab; each tab keeps its own authorization.
    path("settings/", views.settings_view, name="settings"),
    path("settings/practice/", views.settings_practice_view, name="settings-practice"),
    path("settings/professionals/", views.settings_professionals_view, name="settings-professionals"),
    path("settings/professionals/new/", views.settings_professional_new_view, name="settings-professional-new"),
    path("settings/professionals/<uuid:professional_id>/", views.professional_edit_view, name="settings-professional"),
    path("settings/rooms/", views.settings_rooms_view, name="settings-rooms"),
    path("settings/rooms/new/", views.settings_room_new_view, name="settings-room-new"),
    path("settings/rooms/<uuid:room_id>/", views.room_edit_view, name="settings-room"),
    path("settings/types/", views.settings_types_view, name="settings-types"),
    path("settings/types/new/", views.settings_type_new_view, name="settings-type-new"),
    path("settings/types/<uuid:type_id>/", views.type_edit_view, name="settings-type"),
    path("settings/schedules/", views.settings_schedules_view, name="settings-schedules"),
    path("settings/schedules/new/", views.settings_schedule_new_view, name="settings-schedule-new"),
    path("settings/schedules/<uuid:schedule_id>/", views.settings_schedule_view, name="settings-schedule"),
    path(
        "settings/schedules/<uuid:schedule_id>/periods/",
        views.settings_schedule_periods_view,
        name="settings-schedule-periods",
    ),
    path(
        "settings/schedules/<uuid:schedule_id>/slot/", views.settings_schedule_slot_view, name="settings-schedule-slot"
    ),
    path("settings/schedules/<uuid:schedule_id>/types/", views.schedule_types_view, name="settings-schedule-types"),
    path("settings/schedules/<uuid:schedule_id>/online/", views.schedule_online, name="settings-schedule-online"),
    path("settings/schedules/<uuid:schedule_id>/access/", views.schedule_access_view, name="settings-schedule-access"),
    path(
        "settings/schedules/<uuid:schedule_id>/periods/<uuid:rule_id>/",
        views.period_edit_view,
        name="settings-period",
    ),
    path(
        "settings/schedules/<uuid:schedule_id>/periods/<uuid:rule_id>/remove/",
        views.period_remove,
        name="settings-period-remove",
    ),
    # The steps of this app in the clinic setup assistant (#242), in its order.
    path("setup/", views.setup_view, name="setup"),
    path("setup/professionals/", views.setup_professionals_view, name="setup-professionals"),
    path("setup/types/", views.setup_types_view, name="setup-types"),
    path("setup/schedules/", views.setup_schedules_view, name="setup-schedules"),
    # The routine of the schedules: the list and calendars, and each schedule's blocks and changed days.
    path("schedules/", views.schedules_view, name="schedules"),
    path("schedules/block/", reschedule_views.block_view, name="block"),
    path("calendars/<uuid:calendar_id>/ics/", views.calendar_ics, name="calendar-ics"),
    path("calendars/<uuid:calendar_id>/subscribe/", views.calendar_subscribe, name="calendar-subscribe"),
    path("schedules/<uuid:schedule_id>/", views.schedule_view, name="schedule"),
    path("schedules/<uuid:schedule_id>/block/", reschedule_views.block_view, name="schedule-block"),
    path("schedules/<uuid:schedule_id>/week/", views.week_view, name="week"),
    path("schedules/<uuid:schedule_id>/day/", views.day_exception_view, name="day-exception"),
    path("schedules/<uuid:schedule_id>/queue/<str:day>/", reception_views.queue_view, name="queue"),
    path("schedules/<uuid:schedule_id>/blocks/<uuid:block_id>/remove/", views.block_remove, name="block-remove"),
    path("appointments/<uuid:appointment_id>/", views.appointment_view, name="appointment"),
    path("appointments/<uuid:appointment_id>/reschedule/", booking_views.appointment_reschedule, name="reschedule"),
    path("appointments/<uuid:appointment_id>/cancel/", views.appointment_cancel, name="cancel"),
    # Before the transitions: the arrival takes the priority mark, and the mark has a page of its own.
    path("appointments/<uuid:appointment_id>/check_in/", views.appointment_check_in, name="check-in"),
    path("appointments/<uuid:appointment_id>/before/", views.appointment_before, name="appointment-before"),
    path("appointments/<uuid:appointment_id>/undo_check_in/", views.appointment_undo_check_in, name="undo-check-in"),
    path("appointments/<uuid:appointment_id>/contact/", reschedule_views.appointment_contact, name="contact"),
    path("appointments/<uuid:appointment_id>/priority/", views.appointment_priority, name="priority"),
    path("appointments/<uuid:appointment_id>/modality/", views.appointment_modality, name="modality"),
    path("appointments/<uuid:appointment_id>/<slug:name>/", views.appointment_transition, name="transition"),
    path("patients/<uuid:patient_id>/", views.patient_section, name="patient_section"),
    path("patients/<uuid:patient_id>/book/", views.patient_book, name="patient-book"),
]
