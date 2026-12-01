import logging

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Case, IntegerField, Q, When
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import DetailView, CreateView, ListView, UpdateView

from accounts.models import ResearchPaper
from publications.citations import build_bibtex
from publications.emails import send_paper_advisor_ack_email
from publications.forms import PublicationForm
from publications.models import Publication
from .utils import count_download, process_publication_form

logger = logging.getLogger(__name__)


def _get_visible_publication(pk, user):
    """The single visibility rule for a publication's own pages: public once
    approved, otherwise visible only to its own authors. Shared by the detail
    page and the citation download so there's one place that decides this,
    not two hand-rolled checks."""
    obj = get_object_or_404(Publication, pk=pk)

    if obj.status == 'approved':
        return obj

    authors_users = [author.user for author in obj.authors.all() if author.user]

    if user.is_authenticated and user in authors_users:
        return obj

    raise Http404("This publication is not available.")


class PublicationDetailView(DetailView):
    model = Publication
    template_name = 'publications/publication_detail.html'
    context_object_name = 'publication'

    def get_object(self, queryset=None):
        return _get_visible_publication(self.kwargs['pk'], self.request.user)


class PublicationCreateView(LoginRequiredMixin, CreateView):
    model = Publication
    form_class = PublicationForm
    template_name = 'publications/publication_form.html'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        publication = process_publication_form(self.request, form)
        # A fellow's revision inherits its original's advisor response; a
        # student's revision goes back to the advisor like a new paper.
        if (publication.is_job_market and publication.jm_advisor_id
                and (publication.revision_of_id is None or form.is_student)):
            send_paper_advisor_ack_email(publication)
        return redirect(reverse_lazy('publications'))


class PublicationUpdateView(LoginRequiredMixin, UpdateView):
    model = Publication
    form_class = PublicationForm
    template_name = 'publications/publication_form.html'

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)

        if not obj.is_authored_by(self.request.user):
            raise Http404("You don't have permission to edit this publication.")

        return obj

    def form_valid(self, form):
        process_publication_form(self.request, form)
        return redirect(reverse_lazy('publications'))

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()

        publication_form = PublicationForm(request.POST, request.FILES, instance=self.object)

        if publication_form.is_valid():
            publication = process_publication_form(self.request, publication_form)
            if publication_form.advisor_changed:
                send_paper_advisor_ack_email(publication)
            messages.success(request, "Paper updated successfully.")
            return redirect("publications")

        return self.render_to_response(self.get_context_data(form=publication_form))


class AdvisedPapersView(LoginRequiredMixin, ListView):
    """Job market papers naming the logged-in researcher as advisor.

    The advisor confirms or declines here; the response is recorded on the
    paper for the Labor Hub team to review.
    """
    template_name = 'publications/advised_papers.html'
    context_object_name = 'papers'
    paginate_by = 12

    def get_queryset(self):
        return (
            Publication.objects.filter(
                jm_advisor=self.request.user, is_job_market=True)
            .select_related('submitted_by')
            .prefetch_related('author_links__author__user')
            .annotate(
                _pending_first=Case(
                    When(jm_advisor_acknowledged__isnull=True, then=0),
                    default=1,
                    output_field=IntegerField(),
                )
            )
            .order_by('_pending_first', '-applied_at')
        )


def _get_own_advised_paper(request, pk):
    """The jm_advisor filter IS the authorization check; a wrong user gets a 404."""
    return get_object_or_404(
        Publication, pk=pk, jm_advisor=request.user, is_job_market=True,
    )


def _record_response(request, pk, acknowledged):
    paper = _get_own_advised_paper(request, pk)
    if paper.has_advisor_response:
        messages.error(request, "You have already responded to this paper.")
    else:
        paper.jm_advisor_acknowledged = acknowledged
        paper.jm_advisor_responded_at = timezone.now()
        paper.save(update_fields=[
            'jm_advisor_acknowledged', 'jm_advisor_responded_at'])
        if acknowledged and paper.status == 'approved':
            # A new advisor on a published paper goes on the title page only now.
            try:
                paper.rebuild_covered_pdf()
            except Exception:
                logger.exception("Could not rebuild the cover of paper %s", paper.pk)
        messages.success(
            request,
            "Thanks - your response has been recorded."
            if acknowledged else "Recorded that you declined this paper.",
        )
    return redirect('advised_papers')


@login_required
@require_POST
def paper_ack_confirm(request, pk):
    return _record_response(request, pk, True)


@login_required
@require_POST
def paper_ack_decline(request, pk):
    return _record_response(request, pk, False)


@require_GET
def publication_download(request, pk):
    """Serve a paper's PDF and record the download (see count_download()).

    Served from here rather than linking straight to `pdf.url` so the
    saved filename matches publication_bibtex's naming and so the count can
    be recorded on the same request -- a plain media-file link would give
    neither."""
    publication = _get_visible_publication(pk, request.user)
    if not publication.pdf:
        raise Http404("This publication has no PDF yet.")

    count_download(request, publication)

    number = publication.display_number or publication.pk
    filename = f"DP{number}-{slugify(publication.title)[:60]}.pdf"
    return FileResponse(
        publication.pdf.open('rb'), as_attachment=True, filename=filename)


@staff_member_required
@require_GET
def publication_file(request, name):
    """Stream a stored paper file (the admin's links to a paper's PDFs and to an
    application's research samples).

    The bucket has no public address, so Django serves it. Only a name some paper
    actually holds is served, so this can't be pointed at any other file."""
    publication = Publication.objects.filter(
        Q(pdf=name) | Q(pdf_original=name)).first()
    if publication is not None:
        field = publication.pdf if publication.pdf.name == name else publication.pdf_original
    else:
        sample = ResearchPaper.objects.filter(paper=name).first()
        if sample is None:
            raise Http404("No paper has that file.")
        field = sample.paper
    return FileResponse(field.open('rb'), content_type='application/pdf')


@require_GET
def publication_bibtex(request, pk):
    """Download a BibTeX .bib file citing this paper. 404 until the paper
    has a display_number -- a citation naming an unstable/blank number
    shouldn't circulate."""
    publication = _get_visible_publication(pk, request.user)
    if publication.display_number is None:
        raise Http404("This publication does not have a citation yet.")

    url = request.build_absolute_uri(
        reverse('publication_detail', kwargs={'pk': publication.pk})
    )
    body = build_bibtex(publication, url)
    filename = f"DP{publication.display_number}-{slugify(publication.title)[:60]}.bib"

    response = HttpResponse(body, content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
