"""View tests for the core app.

Includes the original lightweight Flowbite-cleanup smoke tests (page renders on
an empty database) plus behavioral coverage of the home context, map, JSON API
endpoints, account list views, and search.
"""

from datetime import datetime, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from core.models import City
from events.models import Event
from jobs.models import Job
from publications.models import Author, Publication
from seminars.models import Seminar


def make_user(email="user@example.com", first_name="Jane", last_name="Doe",
              role=CustomUser.Role.RESEARCHER, country_code="US"):
    user = CustomUser.objects.create_user(
        email=email, password="pass12345",
        first_name=first_name, last_name=last_name, role=role, is_active=True,
    )
    user.profile.country_code = country_code
    user.profile.position = "Professor"
    user.profile.save()
    return user


class SmokeTestBase(TestCase):
    """Shared base for the cleanup's view smoke tests."""


class HomeSmokeTests(SmokeTestBase):
    def test_home_page_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/home.html")


class SeminarsSmokeTests(SmokeTestBase):
    def test_seminars_list_renders(self):
        response = self.client.get(reverse("seminars-list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "seminars/seminars_list.html")

    def test_seminars_list_pagination_request_renders(self):
        response = self.client.get(reverse("seminars-list"), {"page": 1})
        self.assertEqual(response.status_code, 200)


class HomeContextTests(TestCase):
    def test_home_context_includes_recent_content(self):
        host = make_user(email="host@example.com")
        Event.objects.create(
            title="Upcoming Conf", description="d",
            date=timezone.now() + timedelta(days=3),
            location="Ithaca", status="approved", host=host,
        )
        Seminar.objects.create(
            visitor_name="Upcoming Visitor",
            university_name="Cornell University",
            visit_start=timezone.localdate() + timedelta(days=4),
            description="d",
            status="approved",
        )
        publication = Publication.objects.create(
            title="Recent Paper", abstract="a", status="approved",
        )
        publication.authors.add(Author.objects.create(user=host, name="Host User"))
        Job.objects.create(
            title="New Postdoc", description="d", url="https://example.com",
            deadline=timezone.localdate() + timedelta(days=30),
            status="approved",
        )

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        kinds = {e["obj"].title if e["kind"] != "visit" else e["obj"].visitor_name: e["label"]
                 for e in response.context["recent_announcements"]}
        self.assertEqual(kinds["Upcoming Conf"], "Event")
        self.assertEqual(kinds["Upcoming Visitor"], "Visit")
        self.assertEqual(kinds["New Postdoc"], "Job")
        paper_titles = [p.title for p in response.context["recent_papers"]]
        self.assertIn("Recent Paper", paper_titles)
        self.assertContains(response, "New announcements")
        self.assertContains(response, reverse("map"))


class HomeContentHasNoEmojiTests(TestCase):
    def test_event_location_on_home_page_has_no_pin_emoji(self):
        Event.objects.create(
            title="Conf", description="d",
            date=timezone.now() + timedelta(days=3),
            location="Ithaca", status="approved",
        )
        response = self.client.get("/")
        self.assertNotContains(response, "📍")


class HomeEventTimeDisplayTests(TestCase):
    def test_home_card_does_not_show_a_utc_time_for_a_midnight_local_event(self):
        # The event form only collects a date, so a saved event is stored as
        # local midnight -- which timezone.make_aware turns into 04:00 or
        # 05:00 UTC depending on daylight saving. Raw strftime on that value
        # used to print the UTC time verbatim instead of localizing it.
        naive_midnight = datetime.combine(
            timezone.localdate() + timedelta(days=3), datetime.min.time())
        Event.objects.create(
            title="Midnight Event", description="d",
            date=timezone.make_aware(naive_midnight),
            location="Ithaca", status="approved",
        )
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "04:00")
        self.assertNotContains(response, "05:00")


class MapViewTests(TestCase):
    def test_map_renders(self):
        response = self.client.get(reverse("map"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/map.html")

    def test_map_labels_papers_generically_not_just_discussion(self):
        """The map counts every approved paper, job market included, so its
        own toggle/copy must not say "discussion papers" specifically (the
        site nav's unrelated "Discussion Papers" link is out of scope)."""
        response = self.client.get(reverse("map"))
        content = response.content.decode()
        self.assertIn('class="map-toggle">Research Papers</button>', content)
        self.assertNotIn('class="map-toggle">Discussion Papers</button>', content)
        self.assertNotIn("discussion papers", content)


class MapSummaryApiTests(TestCase):
    def test_summary_counts_scholars_and_papers(self):
        make_user(email="us@example.com", country_code="US")
        publication = Publication.objects.create(
            title="Paper", abstract="a",
            status="approved", country_code="US",
        )
        publication.authors.add(Author.objects.create(user=None, name="Anon"))

        response = self.client.get(reverse("map_summary"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["US"], {"scholars": 1, "papers": 1})

    def test_summary_excludes_pending_papers(self):
        Publication.objects.create(
            title="Pending", abstract="a",
            status="pending", country_code="FR",
        )
        response = self.client.get(reverse("map_summary"))
        self.assertNotIn("FR", response.json())

    def test_summary_excludes_none_and_multinational_papers(self):
        for code in ("NONE", "MULTI"):
            Publication.objects.create(
                title=f"Paper {code}", abstract="a", status="approved",
                country_code=code,
            )
        data = self.client.get(reverse("map_summary")).json()
        self.assertNotIn("NONE", data)
        self.assertNotIn("MULTI", data)

    def test_country_detail_404s_for_a_sentinel_code(self):
        response = self.client.get(reverse("map_country_detail", args=["MULTI"]))
        self.assertEqual(response.status_code, 404)


class MapCountryDetailTests(TestCase):
    def test_detail_renders_scholars_and_papers(self):
        make_user(email="us@example.com", first_name="Ada", last_name="Lovelace",
                  country_code="US")
        publication = Publication.objects.create(
            title="Recent Paper", abstract="a",
            status="approved", country_code="US",
        )
        publication.authors.add(Author.objects.create(user=None, name="Anon"))

        response = self.client.get(reverse("map_country_detail", args=["US"]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "partials/_map_panel.html")
        content = response.content.decode()
        self.assertIn("United States", content)
        self.assertIn("Ada Lovelace", content)
        self.assertIn("Recent Paper", content)
        self.assertIn('data-metric="scholars"', content)
        self.assertIn('data-metric="papers"', content)

    def test_detail_caps_at_five_with_see_all_link(self):
        for index in range(7):
            make_user(email=f"s{index}@example.com", first_name=f"Name{index}",
                      last_name="Z", country_code="US")

        response = self.client.get(reverse("map_country_detail", args=["US"]))
        content = response.content.decode()
        self.assertIn("See all 7 researchers", content)
        self.assertIn("countries=US", content)
        self.assertEqual(content.count('href="/profile/'), 5)

    def test_detail_empty_country_shows_placeholders(self):
        response = self.client.get(reverse("map_country_detail", args=["JP"]))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("No researchers are based here yet.", content)
        self.assertIn("No research papers are based here yet.", content)


class SearchAccountsTests(TestCase):
    def test_search_returns_matching_users(self):
        make_user(email="jane@example.com", first_name="Jane", last_name="Doe")
        response = self.client.get(reverse("search_accounts"), {"q": "Jane"})
        data = response.json()
        self.assertTrue(any(item["value"] == "Jane Doe" for item in data))


class CitiesByCountryTests(TestCase):
    def test_returns_cities_for_a_valid_country(self):
        City.objects.create(geoname_id=1, name="Ithaca", country_code="US", population=30000)
        City.objects.create(geoname_id=2, name="Paris", country_code="FR", population=2000000)
        response = self.client.get(reverse("cities-by-country"), {"country": "us"})
        self.assertEqual(response.json(), {"cities": ["Ithaca"]})

    def test_invalid_country_code_returns_empty_list(self):
        response = self.client.get(reverse("cities-by-country"), {"country": "ZZ"})
        self.assertEqual(response.json(), {"cities": []})

    def test_missing_country_returns_empty_list(self):
        response = self.client.get(reverse("cities-by-country"))
        self.assertEqual(response.json(), {"cities": []})


class CitySearchTests(TestCase):
    def test_short_query_returns_empty(self):
        City.objects.create(geoname_id=1, name="Lyon", country_code="FR", population=500000)
        response = self.client.get(reverse("city-search"), {"q": "l"})
        self.assertEqual(response.json(), {"cities": []})

    def test_prefix_match_ranks_by_population(self):
        City.objects.create(
            geoname_id=1, name="New York", country_code="US",
            admin1_name="New York", population=8000000)
        City.objects.create(
            geoname_id=2, name="Newport", country_code="US",
            admin1_name="Rhode Island", population=25000)
        response = self.client.get(reverse("city-search"), {"q": "new"})
        names = [c["name"] for c in response.json()["cities"]]
        self.assertEqual(names, ["New York", "Newport"])

    def test_infix_match_is_included(self):
        City.objects.create(
            geoname_id=1, name="New York", country_code="US",
            admin1_name="New York", population=8000000)
        response = self.client.get(reverse("city-search"), {"q": "york"})
        names = [c["name"] for c in response.json()["cities"]]
        self.assertIn("New York", names)

    def test_results_capped_at_twelve(self):
        for i in range(20):
            City.objects.create(
                geoname_id=i, name=f"Springfield {i}", country_code="US",
                population=1000 + i)
        response = self.client.get(reverse("city-search"), {"q": "springfield"})
        self.assertEqual(len(response.json()["cities"]), 12)

    def test_city_without_admin1_name_gets_a_two_part_label(self):
        City.objects.create(geoname_id=1, name="London", country_code="GB", population=9000000)
        response = self.client.get(reverse("city-search"), {"q": "london"})
        result = response.json()["cities"][0]
        self.assertEqual(result["label"], "London, United Kingdom")


class PublicationsListViewTests(TestCase):
    def test_only_approved_publications_shown(self):
        approved = Publication.objects.create(
            title="Approved", abstract="a",
            status="approved",
        )
        pending = Publication.objects.create(
            title="Pending", abstract="a",
            status="pending",
        )
        response = self.client.get(reverse("publications"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "publications/publications.html")
        self.assertIn(approved, response.context["publications"])
        self.assertNotIn(pending, response.context["publications"])

    def test_country_pill_filter(self):
        us_paper = Publication.objects.create(
            title="US Paper", abstract="a",
            status="approved", country_code="US",
        )
        fr_paper = Publication.objects.create(
            title="FR Paper", abstract="a",
            status="approved", country_code="FR",
        )
        response = self.client.get(reverse("publications"), {"countries": "US"})
        self.assertIn(us_paper, response.context["publications"])
        self.assertNotIn(fr_paper, response.context["publications"])

    def test_country_pill_filter_matches_multinational(self):
        multi = Publication.objects.create(
            title="Multi Paper", abstract="a",
            status="approved", country_code="MULTI",
        )
        us_paper = Publication.objects.create(
            title="US Paper", abstract="a",
            status="approved", country_code="US",
        )
        response = self.client.get(
            reverse("publications"), {"countries": "Multinational"})
        self.assertIn(multi, response.context["publications"])
        self.assertNotIn(us_paper, response.context["publications"])

    def test_topic_pill_filter(self):
        match = Publication.objects.create(
            title="Wages", abstract="a",
            status="approved", topic=["Minimum wages"],
        )
        other = Publication.objects.create(
            title="Migration", abstract="a",
            status="approved", topic=["Migration"],
        )
        response = self.client.get(reverse("publications"), {"topics": "Minimum wages"})
        self.assertIn(match, response.context["publications"])
        self.assertNotIn(other, response.context["publications"])

    def test_recommended_keywords_payload_present(self):
        response = self.client.get(reverse("publications"))
        self.assertIn("recommended_keywords", response.context)

    def test_empty_topics_pill_does_not_exclude_every_paper(self):
        """Regression: an empty pill input now submits topics=[] (see
        syncHidden() in publications.html); this must behave like no filter
        at all, not like a bogus "[]" search term that matches nothing."""
        paper = Publication.objects.create(
            title="Wages", abstract="a", status="approved", topic=["Minimum wages"],
        )
        response = self.client.get(reverse("publications"), {"topics": "[]"})
        self.assertIn(paper, response.context["publications"])

    def test_comma_containing_topic_survives_a_sort_round_trip(self):
        """The hidden topics field is re-serialized into the sort/pagination
        forms' hidden inputs on every page render; a keyword containing a
        comma must not get split into separate terms by that round trip."""
        term = "Structural models of health, retirement, and savings"
        Publication.objects.create(
            title="Health", abstract="a", status="approved", topic=[term],
        )
        response = self.client.get(
            reverse("publications"), {"topics": f'["{term}"]', "sort": "title"})
        self.assertEqual(response.context["selected_topics"], [term])
        self.assertIn(term, response.context["selected_topics_serialized"])

    def test_card_links_member_authors_but_not_external_ones(self):
        member = make_user(email="authormember@example.com")
        paper = Publication.objects.create(
            title="Co-authored", abstract="a",
            status="approved",
        )
        paper.authors.add(Author.objects.create(user=member, name="A Member"))
        paper.authors.add(Author.objects.create(user=None, name="Outside Collaborator"))
        response = self.client.get(reverse("publications"))
        self.assertContains(
            response, f'href="{reverse("profile", args=[member.pk])}"')
        self.assertContains(response, "Outside Collaborator")
        content = response.content.decode()
        self.assertIn('id="recommended-keywords-data"', content)
        self.assertIn("Minimum wages", content)

    def test_job_market_checkbox_filter(self):
        jm_paper = Publication.objects.create(
            title="Job Market", abstract="a",
            status="approved", is_job_market=True,
        )
        regular = Publication.objects.create(
            title="Regular", abstract="a",
            status="approved", is_job_market=False,
        )
        response = self.client.get(reverse("publications"), {"job_market": "1"})
        self.assertIn(jm_paper, response.context["publications"])
        self.assertNotIn(regular, response.context["publications"])

    def test_type_filter_and_heading(self):
        jm = Publication.objects.create(
            title="Job Market", abstract="a", status="approved", is_job_market=True)
        dp = Publication.objects.create(
            title="Regular", abstract="a", status="approved", is_job_market=False)
        url = reverse("publications")

        response = self.client.get(url, {"type": "job_market"})
        self.assertIn(jm, response.context["publications"])
        self.assertNotIn(dp, response.context["publications"])
        self.assertEqual(response.context["page_heading"], "Job Market Papers")

        response = self.client.get(url, {"type": "discussion"})
        self.assertIn(dp, response.context["publications"])
        self.assertNotIn(jm, response.context["publications"])
        self.assertEqual(response.context["page_heading"], "Discussion Papers")

        response = self.client.get(url)
        self.assertIn(jm, response.context["publications"])
        self.assertIn(dp, response.context["publications"])
        self.assertEqual(response.context["page_heading"], "Research Papers")

    def test_sort_by_most_downloaded_is_staff_only(self):
        """Download counts are internal-use only -- see the download-count
        span and this sort option in publication_detail.html/publications.html,
        both gated the same way as this server-side check."""
        popular = Publication.objects.create(
            title="Popular", abstract="a", status="approved", download_count=10)
        obscure = Publication.objects.create(
            title="Obscure", abstract="a", status="approved", download_count=1)

        staff = make_user(email="staff-sort@example.com")
        staff.is_staff = True
        staff.save()
        self.client.force_login(staff)
        response = self.client.get(reverse("publications"), {"sort": "downloads"})
        publications = list(response.context["publications"])
        self.assertLess(publications.index(popular), publications.index(obscure))
        self.assertContains(response, "Most downloaded")

    def test_sort_by_most_downloaded_is_ignored_for_a_non_staff_request(self):
        Publication.objects.create(
            title="Popular", abstract="a", status="approved", download_count=10)
        Publication.objects.create(
            title="Obscure", abstract="a", status="approved", download_count=1)
        response = self.client.get(reverse("publications"), {"sort": "downloads"})
        self.assertEqual(response.context["sort"], "newest")
        self.assertNotContains(response, "Most downloaded")


class ScholarsListViewTests(TestCase):
    def test_scholars_list_links_to_world_map(self):
        response = self.client.get(reverse("scholars"))
        self.assertContains(response, reverse("map"))

    def test_scholars_list_shows_no_photos(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        scholar = make_user(email="withphoto@example.com")
        scholar.profile.avatar = SimpleUploadedFile(
            "avatar.png", b"fake-image-bytes", content_type="image/png")
        scholar.profile.save()

        response = self.client.get(reverse("scholars"))
        self.assertContains(response, scholar.first_name)
        self.assertNotContains(response, scholar.profile.avatar.url)
        self.assertNotContains(response, "default-avatar.png")

    def test_scholars_render_as_full_width_rows_not_a_grid(self):
        make_user(email="row@example.com")
        response = self.client.get(reverse("scholars"))
        self.assertTemplateUsed(response, "partials/cards/_scholar_card.html")
        self.assertNotContains(response, "xl:grid-cols-3")

    def test_scholar_row_shows_the_same_details_as_before(self):
        student = make_user(email="stu@example.com", first_name="Sally",
                            role=CustomUser.Role.STUDENT)
        student.profile.position = "PhD Candidate"
        student.profile.university_name = "Example University"
        student.profile.research_interests = ["Migration"]
        student.profile.save()

        response = self.client.get(reverse("scholars"))
        self.assertContains(response, "Sally")
        self.assertContains(response, "Student")
        self.assertContains(response, "PhD Candidate · Example University")
        self.assertContains(response, "Migration")
        self.assertContains(response, f'href="{reverse("profile", kwargs={"pk": student.pk})}"')

    def test_no_matches_shows_empty_state(self):
        response = self.client.get(reverse("scholars"), {"q": "nobody-matches-this"})
        self.assertContains(response, "No researchers match your criteria.")

    def test_scholars_list_shows_all_members(self):
        researcher = make_user(email="r@example.com", role=CustomUser.Role.RESEARCHER)
        student = make_user(email="s@example.com", role=CustomUser.Role.STUDENT)
        response = self.client.get(reverse("scholars"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(researcher, response.context["users"])
        self.assertIn(student, response.context["users"])

    def test_scholars_list_excludes_admins(self):
        member = make_user(email="r@example.com", role=CustomUser.Role.RESEARCHER)
        admin = make_user(email="a@example.com", role=CustomUser.Role.ADMIN)
        response = self.client.get(reverse("scholars"))
        self.assertIn(member, response.context["users"])
        self.assertNotIn(admin, response.context["users"])

    def test_role_filter_shows_only_students(self):
        researcher = make_user(email="r@example.com", role=CustomUser.Role.RESEARCHER)
        student = make_user(email="s@example.com", role=CustomUser.Role.STUDENT)
        response = self.client.get(reverse("scholars"), {"role": "student"})
        self.assertIn(student, response.context["users"])
        self.assertNotIn(researcher, response.context["users"])

    def test_role_filter_shows_only_researchers(self):
        researcher = make_user(email="r@example.com", role=CustomUser.Role.RESEARCHER)
        student = make_user(email="s@example.com", role=CustomUser.Role.STUDENT)
        response = self.client.get(reverse("scholars"), {"role": "researcher"})
        self.assertIn(researcher, response.context["users"])
        self.assertNotIn(student, response.context["users"])

    def test_name_search_filters_results(self):
        match = make_user(email="match@example.com", first_name="Alice", last_name="Smith")
        other = make_user(email="other@example.com", first_name="Bob", last_name="Jones")
        response = self.client.get(
            reverse("scholars"), {"q": "Alice", "filter": "name"})
        self.assertIn(match, response.context["users"])
        self.assertNotIn(other, response.context["users"])

    def test_country_pill_filter(self):
        us_user = make_user(email="us@example.com", country_code="US")
        fr_user = make_user(email="fr@example.com", country_code="FR")
        response = self.client.get(reverse("scholars"), {"countries": "US"})
        self.assertIn(us_user, response.context["users"])
        self.assertNotIn(fr_user, response.context["users"])

    def test_interests_pill_filter(self):
        match = make_user(email="econ@example.com")
        match.profile.research_interests = ["Labor economics"]
        match.profile.save()
        other = make_user(email="bio@example.com")
        other.profile.research_interests = ["Biology"]
        other.profile.save()
        response = self.client.get(
            reverse("scholars"), {"interests": "Labor economics"})
        self.assertIn(match, response.context["users"])
        self.assertNotIn(other, response.context["users"])

    def test_recommended_keywords_payload_present(self):
        response = self.client.get(reverse("scholars"))
        self.assertIn("recommended_keywords", response.context)
        content = response.content.decode()
        self.assertIn('id="recommended-keywords-data"', content)
        self.assertIn("interests-pill-input", content)

    def test_default_sort_is_by_last_name(self):
        zoe = make_user(email="zoe@example.com", first_name="Zoe", last_name="Adams")
        adam = make_user(email="adam@example.com", first_name="Adam", last_name="Zeta")
        response = self.client.get(reverse("scholars"))
        users = list(response.context["users"])
        self.assertLess(users.index(zoe), users.index(adam))

    def test_empty_interests_pill_does_not_exclude_every_scholar(self):
        """Regression: an empty pill input now submits interests=[] (see
        syncHidden() in users_list.html); this must behave like no filter at
        all, not like a bogus "[]" search term that matches nothing."""
        user = make_user(email="econ@example.com")
        response = self.client.get(reverse("scholars"), {"interests": "[]"})
        self.assertIn(user, response.context["users"])

    def test_comma_containing_interest_survives_a_sort_round_trip(self):
        term = "Structural models of health, retirement, and savings"
        match = make_user(email="econ@example.com")
        match.profile.research_interests = [term]
        match.profile.save()
        response = self.client.get(
            reverse("scholars"), {"interests": f'["{term}"]', "sort": "newest"})
        self.assertEqual(response.context["selected_interests"], [term])
        self.assertIn(term, response.context["selected_interests_serialized"])


class ResearchersDirectoryTests(TestCase):
    """The directory lists every member, so it is the researchers directory."""

    def test_lives_at_researchers_and_says_researchers(self):
        self.assertEqual(reverse("scholars"), "/researchers/")
        response = self.client.get("/researchers/")
        self.assertContains(response, '<h2 aria-level="1">Researchers</h2>', html=True)
        self.assertNotContains(response, "Fellows")

    def test_old_urls_redirect_with_their_query(self):
        for old in ("/scholars/", "/fellows/"):
            response = self.client.get(old + "?countries=US&sort=newest")
            self.assertRedirects(
                response, "/researchers/?countries=US&sort=newest", status_code=301)

    def test_nav_and_home_use_researchers_wording(self):
        home = self.client.get(reverse("home"))
        self.assertContains(home, "Meet researchers")
        self.assertNotContains(home, "Fellow")
        self.assertEqual(
            self.client.get("/researchers/").context["nav_section"], "scholars")


class FaqDiscussionPaperSeriesTests(TestCase):
    def test_answers_whether_a_paper_can_go_to_other_series(self):
        page = self.client.get(reverse("faq"))
        self.assertContains(page, "can I submit to other working paper series?")
        self.assertContains(page, "may be published in other outlets")


class PublicationsListNumberOrderTests(TestCase):
    """The papers list sorts by paper number, not by when it was submitted."""

    def setUp(self):
        from publications.tests.test_models import make_publication

        def paper(title, **kw):
            return make_publication(title=title, status="approved", **kw)

        # Submitted in an order that differs from the numbering.
        self.d2 = paper("d2", discussion_paper_number=2)
        self.j1 = paper("j1", is_job_market=True, job_market_paper_number=1)
        self.d3 = paper("d3", discussion_paper_number=3)
        self.rev = paper("d2.1", revision_of=self.d2, revision_number=1)
        self.j2 = paper("j2", is_job_market=True, job_market_paper_number=2)
        self.d1 = paper("d1", discussion_paper_number=1)

    def titles(self, **params):
        response = self.client.get(reverse("publications"), params)
        return [p.title for p in response.context["publications"]]

    def test_all_papers_goes_by_date_submitted_and_shows_both_types(self):
        # Created d2, j1, d3, d2.1, j2, d1, so newest first is the reverse.
        self.assertEqual(self.titles(), ["d1", "j2", "d2.1", "d3", "j1", "d2"])
        self.assertEqual(self.titles(sort="oldest"), ["d2", "j1", "d3", "d2.1", "j2", "d1"])

    def test_a_type_filter_is_highest_number_first_with_revisions_above_their_original(self):
        self.assertEqual(self.titles(type="discussion"), ["d3", "d2.1", "d2", "d1"])
        self.assertEqual(self.titles(type="job_market"), ["j2", "j1"])

    def test_a_type_filter_oldest_is_lowest_number_first(self):
        self.assertEqual(self.titles(type="discussion", sort="oldest"), ["d1", "d2", "d2.1", "d3"])
        self.assertEqual(self.titles(type="job_market", sort="oldest"), ["j1", "j2"])

    def test_a_new_job_market_paper_is_on_page_one_of_all_papers(self):
        from publications.tests.test_models import make_publication
        for n in range(20):  # more than a page of discussion papers
            make_publication(title=f"older{n}", status="approved", discussion_paper_number=100 + n)
        make_publication(title="new jmp", status="approved", is_job_market=True,
                         job_market_paper_number=3)
        self.assertIn("new jmp", self.titles())
