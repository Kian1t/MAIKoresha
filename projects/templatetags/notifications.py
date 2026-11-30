from django import template

from projects.recruitment import notice_roles, recruitment_feed

register = template.Library()


@register.inclusion_tag("projects/notification_bell.html")
def notification_bell(member, deferred=False):
    if not deferred:
        return recruitment_feed(member)
    unread = len(list(notice_roles(member).filter(pk__gt=member.last_seen_opening_id)
                      .order_by("pk").values_list("pk", flat=True)[:9]))
    return {"member": member, "unread": "8+" if unread > 8 else unread, "deferred": True}
