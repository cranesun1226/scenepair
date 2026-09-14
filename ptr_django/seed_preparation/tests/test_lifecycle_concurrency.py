from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections
from django.test import TransactionTestCase

from seed_preparation.services import (
    SeedServiceError,
    archive_preparation,
    create_preparation,
    restore_preparation,
)

from .base import SeedApiMixin


class SeedLifecycleConcurrencyTests(SeedApiMixin, TransactionTestCase):
    def test_two_restores_cannot_exceed_last_available_slot(self):
        user, advertiser = self.create_advertiser("restore-race")
        advertiser.seed_creation_limit = 1
        advertiser.save(update_fields=["seed_creation_limit"])
        first = archive_preparation(create_preparation(user, advertiser, self.seed_payload("a")), user)
        second = archive_preparation(create_preparation(user, advertiser, self.seed_payload("b")), user)
        barrier = Barrier(2)

        def restore(preparation):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                restore_preparation(preparation, user)
                return "restored"
            except SeedServiceError as exc:
                return exc.code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(restore, [first, second]))
        self.assertCountEqual(outcomes, ["restored", "LIMIT_REACHED"])
        self.assertEqual(advertiser.seed_preparations.exclude(status__in=["archived", "trashed"]).count(), 1)
