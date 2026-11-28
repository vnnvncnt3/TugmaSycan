"""Screening exports: a CSV summary (one row per candidate) and a PDF breakdown report."""
import csv
import io
from collections import defaultdict

from django.utils import timezone
from django.utils.text import slugify
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from apps.scoring.models import MatchBreakdown
from apps.scoring.ranking import build_ranking

EXPORT_TYPES = ('csv', 'pdf')
STATUS_LABELS = {
    MatchBreakdown.Status.MET: 'Met',
    MatchBreakdown.Status.PARTIAL: 'Partial',
    MatchBreakdown.Status.MISSING: 'Missing',
}
FORMULA_STARTS = ('=', '+', '-', '@', '\t', '\r')


def export_filename(search, file_type):
    title = slugify(search.job_requirement.title) or 'screening'
    return f'screening_{title}_{timezone.localtime(search.searched_at):%Y%m%d}.{file_type}'


def criterion_label(criterion):
    label = f'{criterion.skill.skill_name} ({criterion.get_criterion_type_display()}'
    if criterion.min_years:
        label += f', {criterion.min_years}+ yrs'
    return label + ')'


def _safe_cell(value):
    """Stop spreadsheet programs from running text such as '=SUM(...)' that came from a resume."""
    text = str(value)
    return "'" + text if text.startswith(FORMULA_STARTS) else text


def collect_results(search, fair_review):
    """Everything an export needs: criteria, plus one dict per candidate in rank order."""
    criteria = list(search.job_requirement.criteria.select_related('skill').order_by('pk'))
    _, rank_by_id = build_ranking(search.candidate_scores.all())
    scores = search.candidate_scores.select_related('resume__batch').order_by(
        '-total_score', 'resume__candidate_name', 'pk')

    status_by_score = defaultdict(dict)
    for item in MatchBreakdown.objects.filter(candidate_score__search_history=search):
        status_by_score[item.candidate_score_id][item.criterion_id] = item.status

    rows = []
    for score in scores:
        statuses = [STATUS_LABELS.get(status_by_score[score.pk].get(c.pk), '') for c in criteria]
        resume = score.resume
        rows.append({
            'rank': rank_by_id[score.pk],
            'name': f'Candidate #{resume.pk}' if fair_review else resume.candidate_name,
            'email': 'Email hidden' if fair_review else resume.candidate_email,
            'batch': resume.batch.batch_name,
            'score': score.total_score,
            'statuses': statuses,
            'met': statuses.count('Met'),
            'partial': statuses.count('Partial'),
            'missing': statuses.count('Missing'),
        })
    return criteria, rows


def build_csv(search, fair_review):
    criteria, rows = collect_results(search, fair_review)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(['Rank', 'Candidate', 'Email', 'Batch', 'Score', 'Met', 'Partial', 'Missing',
                     *[_safe_cell(criterion_label(c)) for c in criteria]])
    for row in rows:
        writer.writerow([row['rank'], _safe_cell(row['name']), _safe_cell(row['email']), _safe_cell(row['batch']),
                         row['score'], row['met'], row['partial'], row['missing'], *row['statuses']])
    # The byte order mark lets Excel read names with accents correctly.
    return ('\ufeff' + buffer.getvalue()).encode('utf-8')


def _table(data, widths, header=True):
    table = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cbd5e1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]
    if header:
        style += [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e2e8f0')),
                  ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold')]
    table.setStyle(TableStyle(style))
    return table


def build_pdf(search, fair_review):
    criteria, rows = collect_results(search, fair_review)
    styles = getSampleStyleSheet()
    cell = styles['BodyText'].clone('cell', fontSize=9, leading=11)

    def para(text, style=cell):
        return Paragraph(escape(str(text)), style)

    run_at = timezone.localtime(search.searched_at)
    scores = [row['score'] for row in rows]
    story = [
        para(search.job_requirement.title, styles['Title']),
        para(f'Screening run on {run_at:%b %d, %Y at %I:%M %p} - {len(criteria)} criteria - {len(rows)} candidates scored',
             styles['Normal']),
    ]
    if scores:
        story.append(para(f'Top score {max(scores):.1f} - average score {sum(scores) / len(scores):.1f}', styles['Normal']))
    if fair_review:
        story.append(para('Fair Review is on: names and emails are hidden.', styles['Normal']))
    story += [Spacer(1, 0.5 * cm), para('Ranking', styles['Heading2'])]

    ranking = [['Rank', 'Candidate', 'Batch', 'Score', 'Met', 'Partial', 'Missing']]
    for row in rows:
        ranking.append([row['rank'], para(row['name']), para(row['batch']), f"{row['score']:.1f}",
                        row['met'], row['partial'], row['missing']])
    story.append(_table(ranking, [1.3 * cm, 5.2 * cm, 4.2 * cm, 1.8 * cm, 1.4 * cm, 1.6 * cm, 1.8 * cm]))

    story += [Spacer(1, 0.6 * cm), para('Match breakdown', styles['Heading2'])]
    labels = [criterion_label(c) for c in criteria]
    for row in rows:
        detail = [['Criterion', 'Result']] + [[para(label), status or '-'] for label, status in zip(labels, row['statuses'])]
        story.append(KeepTogether([
            para(f"#{row['rank']}  {row['name']} - {row['score']:.1f}", styles['Heading3']),
            _table(detail, [12 * cm, 4 * cm]),
            Spacer(1, 0.4 * cm),
        ]))

    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                      title=f'Screening: {search.job_requirement.title}').build(story)
    return buffer.getvalue()