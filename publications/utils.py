import json

from accounts.models import CustomUser
from .models import Author, PublicationAuthor

def handle_authors(raw_input):
    authors = []
    for entry in json.loads(raw_input):
        name = entry['value']
        user_id = entry.get('id')
        if user_id:
            try:
                user = CustomUser.objects.get(id=user_id)
                author, _ = Author.objects.get_or_create(
                    user=user,
                    defaults={ 'name': name or user.get_full_name() }
                )
            except CustomUser.DoesNotExist:
                author, _ = Author.objects.get_or_create(user=None, name=name)
        else:
            matching_user = None
            name_parts = name.split()

            if len(name_parts) >= 2:
                first_name = name_parts[0]
                last_name = ' '.join(name_parts[1:])

                matching_user = CustomUser.objects.filter(
                    first_name__iexact=first_name,
                    last_name__iexact=last_name
                ).order_by('-is_active', 'pk').first()  # an active account beats a deactivated namesake

            if matching_user:
                author, _ = Author.objects.get_or_create(
                    user=matching_user,
                    defaults={'name': name}
                )
            else:
                author, _ = Author.objects.get_or_create(
                    user=None,
                    name=name
                )

        authors.append(author)
    return authors


def set_ordered_authors(publication, authors):
    """Replace ``publication``'s authors with ``authors``, in that exact
    order (Publication.ordered_authors / PublicationAuthor.position).

    Used instead of the plain M2M ``publication.authors.set(...)``, which
    has no concept of order. A name appearing twice (e.g. the same author
    picked twice in the Tagify field) keeps only its first position, since
    (publication, author) is unique.
    """
    deduped = []
    seen_ids = set()
    for author in authors:
        if author.pk not in seen_ids:
            seen_ids.add(author.pk)
            deduped.append(author)

    publication.author_links.all().delete()
    PublicationAuthor.objects.bulk_create([
        PublicationAuthor(publication=publication, author=author, position=position)
        for position, author in enumerate(deduped)
    ])


def handle_keywords(raw_input):
    """Normalise a Tagify value into a flat list of strings.

    Tolerates an empty or malformed value: these fields are optional, so a blank
    submission must produce an empty list rather than raising JSONDecodeError.
    """
    if not (raw_input or '').strip():
        return []
    try:
        entries = json.loads(raw_input)
    except (TypeError, ValueError):
        return []
    if not isinstance(entries, list):
        return []

    keywords = []
    for entry in entries:
        if isinstance(entry, dict):
            value = entry.get('value', '')
        else:
            value = entry
        value = str(value).strip() if value is not None else ''
        if value:
            keywords.append(value)
    return keywords

def process_publication_form(request, form):
    publication = form.save(commit=False)

    # clean_topics_input has already normalised these to a list of exact
    # RECOMMENDED_KEYWORDS values.
    publication.topic = form.cleaned_data.get('topics_input') or []

    if publication.pk is None and request.user.is_authenticated:
        publication.submitted_by = request.user

    if form.advisor_changed:
        # The previous advisor's answer is not the new advisor's.
        publication.jm_advisor_acknowledged = None
        publication.jm_advisor_responded_at = None
        publication.jm_advisor_reminded_at = None

    publication.save()
    form.discard_replaced_files(publication)

    raw_authors = request.POST.get('authors_input', '[]')
    set_ordered_authors(publication, handle_authors(raw_authors))

    # Idempotent and a no-op unless the paper is already numbered and has an
    # upload, so it's simplest (and safest against a missed edge case) to
    # just always re-run it rather than try to detect which fields changed --
    # an editor changing the title/authors on an already-approved paper must
    # not leave a stale cover behind.
    # shortcut: with a changed advisor on a published paper the cover is left alone, so the
    # old advisor stays on the title page until the new one confirms; a title or author
    # edit saved in the same step waits for that too.
    if not (form.advisor_changed and publication.status == 'approved'):
        publication.rebuild_covered_pdf()

    return publication


def count_download(request, publication):
    """Record one download of `publication`, at most once per session.

    Only approved papers are counted -- an author repeatedly opening their
    own still-pending upload to check it shouldn't inflate the number. The
    already-counted pks live in the session so a page refresh, or clicking
    the download link twice, doesn't add a second count; a different
    visitor (a different session) does add their own.
    """
    if publication.status != 'approved':
        return
    counted = request.session.setdefault('counted_downloads', [])
    if publication.pk in counted:
        return
    publication.record_download()
    counted.append(publication.pk)
    request.session['counted_downloads'] = counted
    request.session.modified = True
