"""역할별 API 인증·예외 응답. 도메인의 route 모듈에 의존하지 않는다."""

import json
from functools import wraps

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist, ValidationError

from accounts.beta import public_review
from billing.errors import BillingError
from config.performance import JsonResponse
from config.surfaces import host_matches_surface, is_scenepair_host
from creators import google
from creators.models import CreatorProfile
from creators.views import VerificationRequired, error

from .models import BusinessAccount


def discovery_user(request):
    if settings.PUBLIC_BETA_ENABLED:
        return None
    from creators.views import require_verified_creator

    require_verified_creator(request.user)
    return request.user


def exclude_own_business(query, user):
    return query.exclude(linked_business__user=user) if user is not None else query


def surface_api(
    side,
    authenticated=True,
    cache_control="private, no-store",
    public_beta=False,
    beta_review=False,
):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            expected = (
                settings.ADVERTISER_SITE_URL if side == "business" else settings.INFLUENCER_SITE_URL
            )
            preview = (
                public_beta and settings.PUBLIC_BETA_ENABLED and request.method in {"GET", "HEAD"}
            )
            scene_pair = (
                side == "creator"
                and (
                    preview
                    or beta_review
                    and settings.PUBLIC_BETA_ENABLED
                    and public_review(request)
                )
                and is_scenepair_host(request)
            )
            if not scene_pair and not host_matches_surface(request.get_host(), expected):
                return error("WRONG_SURFACE", 404)
            model = BusinessAccount if side == "business" else CreatorProfile
            if (
                authenticated
                and not preview
                and (
                    not request.user.is_authenticated
                    or not request.user.is_active
                    or not model.objects.filter(user=request.user).exists()
                )
            ):
                return error("LOGIN_REQUIRED", 401)
            try:
                response = view(request, *args, **kwargs)
            except BillingError as exc:
                response = JsonResponse(
                    {"error": exc.code, "detail": exc.detail}, status=exc.status
                )
            except ValidationError as exc:
                response = JsonResponse(
                    {
                        "error": "VALIDATION_ERROR",
                        "detail": " ".join(exc.messages),
                        **(
                            {"field_errors": exc.message_dict}
                            if hasattr(exc, "message_dict")
                            else {}
                        ),
                    },
                    status=400,
                )
            except (ValueError, TypeError, json.JSONDecodeError):
                response = error("INVALID_REQUEST")
            except ObjectDoesNotExist:
                response = error("NOT_FOUND", 404)
            except google.ProviderError as exc:
                response = error(exc.code, 400)
            except VerificationRequired:
                response = error("VERIFICATION_REQUIRED", 403)
            except Exception:
                response = error("INTERNAL_ERROR", 503)
            response["Cache-Control"] = (
                cache_control if response.status_code < 400 else "private, no-store"
            )
            return response

        return wrapped

    return decorator
