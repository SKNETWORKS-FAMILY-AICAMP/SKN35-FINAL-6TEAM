"""work 시험 fixture 를 pytest 에 알린다(시험 파일에서 import 하지 않게)."""

from admin_work_fixtures import admin, db  # noqa: F401
