"""Turn a checked review into the Markdown comment a person can copy.

Built here from validated findings instead of taken from the model, so the
comment can't mention a file, line or link that isn't in the change.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from selfrepair.ci.redaction import redact

if TYPE_CHECKING:
    from selfrepair.ai_reviews.engine import Report

_WORDS: dict[str, dict[str, str]] = {
    "English": {
        "title": "Review by SelfRepair", "one": "I noticed one point worth a look.",
        "many": "I noticed {n} points worth a look.",
        "before": "Please take a look before merging.",
        "none": "I didn't find any significant issues in the reviewed changes.",
        "partial": "This review covers {done} of {all} changed files.",
        "commit": "Reviewed commit", "tests": "Tests were not run.",
    },
    "Italian": {
        "title": "Revisione di SelfRepair", "one": "Ho notato un punto da verificare.",
        "many": "Ho notato {n} punti da verificare.",
        "before": "Vale la pena controllare prima del merge.",
        "none": "Non ho trovato problemi significativi nelle modifiche esaminate.",
        "partial": "Questa revisione copre {done} file modificati su {all}.",
        "commit": "Commit esaminato", "tests": "I test non sono stati eseguiti.",
    },
    "Spanish": {
        "title": "Revisión de SelfRepair", "one": "He visto un punto que conviene revisar.",
        "many": "He visto {n} puntos que conviene revisar.",
        "before": "Conviene revisarlo antes de fusionar.",
        "none": "No he encontrado problemas importantes en los cambios revisados.",
        "partial": "Esta revisión cubre {done} de {all} archivos modificados.",
        "commit": "Commit revisado", "tests": "No se han ejecutado las pruebas.",
    },
    "French": {
        "title": "Revue de SelfRepair", "one": "J'ai relevé un point à vérifier.",
        "many": "J'ai relevé {n} points à vérifier.",
        "before": "Merci d'y jeter un œil avant de fusionner.",
        "none": "Je n'ai pas trouvé de problème important dans les modifications examinées.",
        "partial": "Cette revue couvre {done} fichiers modifiés sur {all}.",
        "commit": "Commit examiné", "tests": "Les tests n'ont pas été exécutés.",
    },
    "German": {
        "title": "Review von SelfRepair", "one": "Mir ist ein Punkt aufgefallen.",
        "many": "Mir sind {n} Punkte aufgefallen.",
        "before": "Bitte vor dem Mergen ansehen.",
        "none": "In den geprüften Änderungen habe ich keine wesentlichen Probleme gefunden.",
        "partial": "Dieses Review umfasst {done} von {all} geänderten Dateien.",
        "commit": "Geprüfter Commit", "tests": "Die Tests wurden nicht ausgeführt.",
    },
    "Dutch": {
        "title": "Review door SelfRepair", "one": "Eén punt viel me op.",
        "many": "{n} punten vielen me op.",
        "before": "Kijk er graag naar voor het mergen.",
        "none": "Ik heb geen belangrijke problemen gevonden in de bekeken wijzigingen.",
        "partial": "Deze review omvat {done} van de {all} gewijzigde bestanden.",
        "commit": "Bekeken commit", "tests": "De tests zijn niet uitgevoerd.",
    },
    "Danish": {
        "title": "Review fra SelfRepair", "one": "Jeg lagde mærke til ét punkt.",
        "many": "Jeg lagde mærke til {n} punkter.",
        "before": "Se gerne på det før merge.",
        "none": "Jeg fandt ingen væsentlige problemer i de gennemgåede ændringer.",
        "partial": "Gennemgangen dækker {done} af {all} ændrede filer.",
        "commit": "Gennemgået commit", "tests": "Testene er ikke kørt.",
    },
}

_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"\b(?:https?|ftp)://\S+|\bwww\.\S+", re.I)
_MENTION = re.compile(r"(?<![\w`])@([A-Za-z0-9][\w/-]*)")


def clean(value: Any, limit: int) -> str:
    """Model text without secrets, HTML, links, or @mentions that would notify people."""
    text = redact(str(value or "")).text.strip()[:limit]
    # Code between backticks is shown as is, so leave it alone.
    parts = re.split(r"(`[^`\n]*`)", text)
    for i in range(0, len(parts), 2):
        part = _LINK.sub(r"\1", _IMAGE.sub(r"\1", parts[i]))
        part = _MENTION.sub(r"`@\1`", _URL.sub("(link removed)", part))
        parts[i] = part.replace("<", "&lt;")
    return "".join(parts)


def write_comment(report: Report, head_sha: str, language: str, detailed: bool) -> str:
    words = _WORDS.get(language, _WORDS["English"])
    count = len(report.findings)
    out = [f"### {words['title']}", report.summary]
    if count:
        line = words["one"] if count == 1 else words["many"].format(n=count)
        if report.recommendation == "changes_recommended":
            line += f" {words['before']}"
        out.append(line)
    elif report.reviewed_files:
        out.append(words["none"])
    for index, item in enumerate(report.findings, 1):
        place = f"{item.file_path}:{item.line_start}".replace("`", "'")
        if item.line_end > item.line_start:
            place += f"-{item.line_end}"
        out.append(f"**{index}. {item.title}** (`{place}`)")
        text = [item.description, item.impact if detailed else None, item.recommendation]
        out.append("\n\n".join(t for t in text if t))
        if detailed and item.suggested_code:
            out.append(f"````\n{item.suggested_code}\n````")
    if detailed and report.suggested_tests:
        out.append("\n".join(f"- [ ] {test}" for test in report.suggested_tests))
    foot = f"{words['commit']}: `{head_sha[:7]}` · {words['tests']}"
    if report.partial:
        part = words["partial"].format(done=report.reviewed_files, all=report.changed_files)
        foot = f"{part}\n\n{foot}"
    out.append(foot)
    return "\n\n".join(part for part in out if part)
