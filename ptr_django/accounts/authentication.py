from rest_framework.authentication import SessionAuthentication


class AdvertiserSessionAuthentication(SessionAuthentication):
    def authenticate_header(self, request):
        return "Session"
