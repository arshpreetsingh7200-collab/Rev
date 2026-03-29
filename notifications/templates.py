"""
Email template library for dunning and recovery communications.
Each template returns a (subject, html_body) tuple.
"""
from __future__ import annotations
from enum import Enum
from typing import Optional


class EmailTemplate(str, Enum):
    SOFT_REMINDER = "soft_reminder"
    CARD_UPDATE_REQUEST = "card_update_request"
    URGENT_NOTICE = "urgent_notice"
    FINAL_WARNING = "final_warning"
    CANCELLATION_NOTICE = "cancellation_notice"
    WIN_BACK_OFFER = "win_back_offer"
    PAYMENT_RECOVERED = "payment_recovered"
    CARD_EXPIRING_SOON = "card_expiring_soon"


def render_email(
    template: EmailTemplate,
    customer_name: str,
    plan_name: str,
    amount_dollars: float,
    update_url: str,
    days_until_cancel: Optional[int] = None,
    discount_percent: Optional[int] = None,
) -> tuple[str, str]:
    """Return (subject, html_body) for the given template."""
    ctx = {
        "name": customer_name.split()[0],  # first name
        "plan": plan_name,
        "amount": f"${amount_dollars:.2f}",
        "url": update_url,
        "days": days_until_cancel or 0,
        "discount": discount_percent or 0,
    }
    return _RENDERERS[template](ctx)


# ---------------------------------------------------------------------------
# Template implementations
# ---------------------------------------------------------------------------

def _soft_reminder(ctx: dict) -> tuple[str, str]:
    subject = f"Action needed: Payment issue on your {ctx['plan']} plan"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>We had trouble processing your {ctx['amount']} payment for <strong>{ctx['plan']}</strong>.</p>
<p>This is usually a temporary hiccup — we'll automatically retry in the next 24 hours.
   If you'd like to resolve it now, please
   <a href="{ctx['url']}">update your payment method</a>.</p>
<p>No action is needed if your card details are correct.</p>
<p>Thanks,<br/>The Billing Team</p>
"""
    return subject, body


def _card_update_request(ctx: dict) -> tuple[str, str]:
    subject = f"Please update your payment method — {ctx['plan']}"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>We've been unable to process your {ctx['amount']} payment for <strong>{ctx['plan']}</strong>.</p>
<p>It looks like your card may be expired or have incorrect details.
   <a href="{ctx['url']}"><strong>Update your payment method now</strong></a>
   to keep your subscription active.</p>
<p>Your account remains accessible while we work through this.</p>
<p>Thanks,<br/>The Billing Team</p>
"""
    return subject, body


def _urgent_notice(ctx: dict) -> tuple[str, str]:
    subject = f"Urgent: Your {ctx['plan']} subscription is at risk"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>We've made several attempts to collect your {ctx['amount']} payment for
   <strong>{ctx['plan']}</strong>, but have been unsuccessful.</p>
<p><strong>Your access may be suspended in {ctx['days']} days</strong> if we cannot
   process a payment.</p>
<p><a href="{ctx['url']}">Resolve this now →</a></p>
<p>The Billing Team</p>
"""
    return subject, body


def _final_warning(ctx: dict) -> tuple[str, str]:
    subject = f"Final notice: {ctx['plan']} subscription ending soon"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>This is a final reminder that your <strong>{ctx['plan']}</strong> subscription
   will be <strong>cancelled in {ctx['days']} days</strong> due to an outstanding
   payment of {ctx['amount']}.</p>
<p>To keep all your data and maintain uninterrupted access,
   <a href="{ctx['url']}">update your billing details immediately</a>.</p>
<p>The Billing Team</p>
"""
    return subject, body


def _cancellation_notice(ctx: dict) -> tuple[str, str]:
    subject = f"Your {ctx['plan']} subscription has been cancelled"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>We're sorry to inform you that your <strong>{ctx['plan']}</strong> subscription
   has been cancelled due to an unresolved payment of {ctx['amount']}.</p>
<p>Your data will be retained for 30 days. You can
   <a href="{ctx['url']}">reactivate your account here</a>.</p>
<p>We hope to see you again soon.<br/>The Billing Team</p>
"""
    return subject, body


def _win_back_offer(ctx: dict) -> tuple[str, str]:
    subject = f"We'd love to have you back — {ctx['discount']}% off {ctx['plan']}"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>We miss having you as a customer! As a thank-you for your past loyalty,
   we're offering you <strong>{ctx['discount']}% off</strong> for the next 3 months
   if you reactivate your <strong>{ctx['plan']}</strong> plan today.</p>
<p><a href="{ctx['url']}">Claim your discount and reactivate →</a></p>
<p>This offer expires in 7 days.</p>
<p>The Billing Team</p>
"""
    return subject, body


def _payment_recovered(ctx: dict) -> tuple[str, str]:
    subject = f"Payment successful — {ctx['plan']} is active"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>Great news! We successfully processed your {ctx['amount']} payment for
   <strong>{ctx['plan']}</strong>. Your subscription is fully active.</p>
<p>Thank you for staying with us.</p>
<p>The Billing Team</p>
"""
    return subject, body


def _card_expiring_soon(ctx: dict) -> tuple[str, str]:
    subject = "Your card is expiring soon — update it to avoid interruption"
    body = f"""
<p>Hi {ctx['name']},</p>
<p>The card we have on file for your <strong>{ctx['plan']}</strong> subscription
   is expiring soon.</p>
<p><a href="{ctx['url']}">Update your payment method</a> now to avoid any
   interruption to your service.</p>
<p>The Billing Team</p>
"""
    return subject, body


_RENDERERS = {
    EmailTemplate.SOFT_REMINDER: _soft_reminder,
    EmailTemplate.CARD_UPDATE_REQUEST: _card_update_request,
    EmailTemplate.URGENT_NOTICE: _urgent_notice,
    EmailTemplate.FINAL_WARNING: _final_warning,
    EmailTemplate.CANCELLATION_NOTICE: _cancellation_notice,
    EmailTemplate.WIN_BACK_OFFER: _win_back_offer,
    EmailTemplate.PAYMENT_RECOVERED: _payment_recovered,
    EmailTemplate.CARD_EXPIRING_SOON: _card_expiring_soon,
}
