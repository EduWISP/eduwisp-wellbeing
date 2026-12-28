# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Una scuola fittizia: classe 2ª A con coordinatore, docente, referente, dirigente,
vicepreside, uno studente con due genitori e un'altra scuola."""

from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from eduwisp_school.models import (
    AssignmentKind,
    Guardian,
    SchoolClass,
    SchoolLevel,
    SchoolYear,
    Section,
    Site,
    Student,
    StudentEnrollment,
    TeachingAssignment,
)
from eduwisp_users.models import Membership, Organization, Role

from eduwisp_wellbeing.models import BullyingReferent


def _utente(nome, org, ruolo, **kw):
    u = get_user_model().objects.create_user(
        nome, email=f"{nome}@scuola.example", password="x-non-usata-1"
    )
    Membership.objects.create(user=u, organization=org, role=ruolo, **kw)
    return u


@pytest.fixture
def s(db):
    org = Organization.objects.create(name="Istituto Fittizio", slug="fittizio")
    altra = Organization.objects.create(name="Altro Istituto", slug="altro")
    sede = Site.objects.create(organization=org, name="Sede", level=SchoolLevel.SECONDARIA_1)
    anno = SchoolYear.objects.create(
        organization=org,
        label="2026/2027",
        start_date=date(2026, 9, 1),
        end_date=date(2027, 8, 31),
        is_current=True,
    )
    sezione = Section.objects.create(organization=org, site=sede, name="A")
    classe = SchoolClass.objects.create(
        organization=org, school_year=anno, section=sezione, year_number=2
    )
    n = SimpleNamespace(org=org, altra=altra, classe=classe)
    n.dirigente = _utente("dirigente", org, Role.SCHOOL_ADMIN)
    n.vice = _utente("vice", org, Role.SCHOOL_ADMIN, is_deputy=True)
    n.coordinatore = _utente("coordinatore", org, Role.TEACHER)
    n.docente = _utente("docente", org, Role.TEACHER)
    n.referente = _utente("referente", org, Role.TEACHER)
    n.it = _utente("it", org, Role.IT_ADMIN)
    n.mamma = _utente("mamma", org, Role.GUARDIAN)
    n.papa = _utente("papa", org, Role.GUARDIAN)
    n.altro_genitore = _utente("altro_genitore", org, Role.GUARDIAN)
    n.estraneo = _utente("estraneo", altra, Role.SCHOOL_ADMIN)
    n.superuser = get_user_model().objects.create_superuser("root", password="x-non-usata-2")
    for docente, tipo in (
        (n.coordinatore, AssignmentKind.COORDINATORE),
        (n.docente, "curricolare"),
    ):
        TeachingAssignment.objects.create(
            organization=org,
            teacher=docente,
            school_year=anno,
            section=sezione,
            school_class=classe,
            kind=tipo,
        )
    BullyingReferent.objects.create(organization=org, user=n.referente)
    n.studente = Student.objects.create(organization=org, display_name="Studente Fittizio")
    StudentEnrollment.objects.create(organization=org, student=n.studente, school_class=classe)
    Guardian.objects.create(organization=org, user=n.mamma, student=n.studente, is_primary=True)
    Guardian.objects.create(organization=org, user=n.papa, student=n.studente)
    return n
