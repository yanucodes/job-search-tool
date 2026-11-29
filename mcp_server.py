"""MCP server giving an AI assistant the tracker's own operations.

The web interface is one way to work through the entries; this is another,
for an assistant such as Claude Code that talks the Model Context Protocol.
It offers the same changes the web interface makes -- adding an entry,
moving it along its timeline, setting its priority, editing its details --
as tools, and runs them through the classes in entries.py and companies.py,
so whatever the assistant writes is checked the way a form is: a status the
kind of entry does not have, or a date that is not one, is refused rather
than stored.

Entries and companies are addressed by their id rather than by their place
in the list, because the list can change between two calls. Every call reads
the files afresh and writes them back at once, so the server and the web
interface can be open at the same time. Nothing is deleted from here; that
stays a click in the web interface.

Run it as a subprocess of the assistant, speaking over stdin and stdout:

    python mcp_server.py
"""

import os
import uuid
from typing import Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

import companies
import entries
import tracker

Kind = Literal["job", "recruiter", "fair", "network"]
Priority = Literal[1, 2, 3]
# Details of an entry that may be edited after it was saved. The timeline,
# priority and free text have tools of their own.
DETAIL_FIELDS = ["title", "company", "location", "url", "published",
                 "contact"]
READ_ONLY = {"readOnlyHint": True}

mcp = FastMCP(
    "job-search-tracker",
    instructions=(
        "Tools for the entries of a job-search tracker: job applications, "
        "recruiter contacts, job fairs and networking efforts, plus a list "
        "of companies worth applying to. Find an entry's id with "
        "list_entries before changing it. Dates are ISO (YYYY-MM-DD). "
        "Statuses depend on the kind of entry; get_entry lists the ones "
        "an entry can take."),
)


def check_date(date, field):
    """Refuse a value that is neither empty nor an ISO date.

    Args:
        date: Value given for a date field.
        field: Name of the field, for the error message.

    Raises:
        ToolError: If the value is not a date the tracker can store.
    """
    if date and not entries.is_date(date):
        raise ToolError(f"{field} must be an ISO date (YYYY-MM-DD), "
                        f"not {date!r}.")


def find(items, item_id, what):
    """Return the item with a given id.

    Args:
        items: Loaded entries or companies.
        item_id: Id to look for.
        what: Name of the kind of item, for the error message.

    Returns:
        The matching item.

    Raises:
        ToolError: If no item has that id.
    """
    for item in items:
        if item.id == item_id:
            return item
    raise ToolError(f"No {what} with id {item_id!r}.")


def summary(entry):
    """Describe an entry in a line's worth of fields, for a list.

    Args:
        entry: An Entry.

    Returns:
        Dictionary with the entry's id, kind, title, company, location,
        status, the date it stands on and its priority.
    """
    return {"id": entry.id, "kind": entry.kind, "title": entry.title,
            "company": entry.company, "location": entry.location,
            "status": entry.status_label, "date": entry.entry_date,
            "priority": entry.priority}


def details(entry):
    """Describe an entry in full, as stored plus what follows from it.

    Args:
        entry: An Entry.

    Returns:
        The stored dictionary of the entry, with its current status and
        the statuses its kind can take added.
    """
    return {**entry.to_dict(), "status": entry.status_label,
            "statuses": entry.statuses}


@mcp.tool(annotations=READ_ONLY)
def list_entries(kind: Kind | None = None, status: str | None = None,
                 search: str | None = None) -> list[dict]:
    """List the saved entries, optionally filtered.

    Args:
        kind: Only entries of this kind: "job" (application), "recruiter",
            "fair" or "network".
        status: Only entries currently in this status, in the wording of
            their kind, e.g. "applied" or "documents sent".
        search: Only entries whose title or company contains this text,
            ignoring case.

    Returns:
        One summary per entry: id, kind, title, company, location, status,
        the date it stands on, and priority (1 high, 2 moderate, 3 low).
    """
    found = tracker.load_applications()
    if kind:
        found = [e for e in found if e.kind == kind]
    if status:
        found = [e for e in found if e.status_label == status]
    if search:
        needle = search.casefold()
        found = [e for e in found if needle in e.title.casefold()
                 or needle in e.company.casefold()]
    return [summary(entry) for entry in found]


@mcp.tool(annotations=READ_ONLY)
def get_entry(entry_id: str) -> dict:
    """Show everything recorded on one entry.

    Args:
        entry_id: Id of the entry, as list_entries gives it.

    Returns:
        The entry's fields and timeline dates, its current status, and the
        statuses its kind can be set to.
    """
    return details(find(tracker.load_applications(), entry_id, "entry"))


@mcp.tool
def add_entry(kind: Kind, title: str, company: str, location: str, url: str,
              published: str = "", applied: str = "", invited: str = "",
              contact: str = "", description: str = "", notes: str = "",
              priority: Priority | None = None) -> dict:
    """Add an entry to the tracker.

    Title, company, location and url are required because the PDF summary
    is built from them. What they stand for depends on the kind: for a
    recruiter contact the company is the agency, for a fair the organiser.

    Args:
        kind: "job" (application), "recruiter", "fair" or "network".
        title: Job title, or what the effort was.
        company: Employer, agency, organiser or person.
        location: Place of the job, agency or event, or "remote".
        url: Link to the posting, agency or event.
        published: Optional ISO date the posting appeared on.
        applied: Optional ISO date of the first action -- applying, first
            contact, or the day of a fair. Empty leaves the entry still to
            be acted on.
        invited: Optional ISO date of the second step, e.g. the day a fair
            was registered for.
        contact: Optional contact person.
        description: Optional few lines on what the job is about.
        notes: Optional remarks of your own.
        priority: Optional priority: 1 high, 2 moderate, 3 low.

    Returns:
        The new entry in full, including its id.
    """
    record = {"title": title.strip(), "company": company.strip(),
              "location": location.strip(), "url": url.strip()}
    missing = [field for field, value in record.items() if not value]
    if missing:
        raise ToolError(f"Still needed: {', '.join(missing)}.")
    for field, date in (("published", published), ("applied", applied),
                        ("invited", invited)):
        check_date(date, field)
    entry_id = uuid.uuid4().hex
    tracker.add_application({"id": entry_id, "published": published,
                             **record}, priority, applied, kind,
                            contact.strip(), invited=invited,
                            description=description.strip(),
                            notes=notes.strip())
    return get_entry(entry_id)


@mcp.tool
def set_status(entry_id: str, status: str, date: str = "") -> dict:
    """Move an entry along its timeline.

    The date of the new status is recorded and the earlier ones kept. For a
    job application the stages follow one another, so going back to an
    earlier status clears the later dates and the decision. Setting
    "interview" again with another date records one more conversation.
    The first status of a kind ("to apply" for a job) clears the whole
    timeline.

    Args:
        entry_id: Id of the entry.
        status: New status. A job takes "to apply", "applied", "invited",
            "interview", "offer" or "rejected"; a fair takes "planned",
            "registered" or "attended". get_entry lists them per entry.
        date: ISO date the status was reached on. Defaults to today.

    Returns:
        The changed entry in full.
    """
    check_date(date, "date")
    applications = tracker.load_applications()
    entry = find(applications, entry_id, "entry")
    if status not in entry.statuses:
        raise ToolError(f"A {entry.label.lower()} takes one of "
                        f"{entry.statuses}, not {status!r}.")
    entry.set_status(status, date)
    tracker.save_applications(applications)
    return details(entry)


@mcp.tool
def reschedule_interview(entry_id: str, new_date: str) -> dict:
    """Move the latest recorded conversation to another day.

    For an interview that was put off: its date is replaced rather than a
    second one added, so the postponed interview is not counted twice.
    Earlier conversations are kept as they are.

    Args:
        entry_id: Id of the entry.
        new_date: ISO date the latest conversation takes place on instead.

    Returns:
        The changed entry in full.
    """
    if not new_date:
        raise ToolError("new_date is needed.")
    check_date(new_date, "new_date")
    applications = tracker.load_applications()
    entry = find(applications, entry_id, "entry")
    if not entry.interview:
        raise ToolError("No conversation is recorded on this entry yet; "
                        "set_status with \"interview\" records the first.")
    entry.interview = entries.date_list(entry.interview[:-1] + [new_date])
    tracker.save_applications(applications)
    return details(entry)


@mcp.tool
def set_priority(entry_id: str, priority: Priority | None) -> dict:
    """Set or clear the priority of an entry.

    Args:
        entry_id: Id of the entry.
        priority: 1 high, 2 moderate, 3 low, or null to clear it.

    Returns:
        The changed entry in full.
    """
    applications = tracker.load_applications()
    entry = find(applications, entry_id, "entry")
    entry.set_priority(priority)
    tracker.save_applications(applications)
    return details(entry)


@mcp.tool
def set_texts(entry_id: str, description: str | None = None,
              notes: str | None = None) -> dict:
    """Replace the description or notes of an entry.

    Both are kept for yourself and never printed in the PDF summary. Only
    job applications have a description.

    Args:
        entry_id: Id of the entry.
        description: New description; an empty string clears it, null
            keeps it as it is.
        notes: New notes; an empty string clears them, null keeps them.

    Returns:
        The changed entry in full.
    """
    applications = tracker.load_applications()
    entry = find(applications, entry_id, "entry")
    texts = {field: value.strip() for field, value
             in (("description", description), ("notes", notes))
             if value is not None}
    refused = set(texts) - set(entry.text_fields)
    if refused:
        raise ToolError(f"A {entry.label.lower()} has no "
                        f"{', '.join(sorted(refused))}.")
    entry.set_texts(texts)
    tracker.save_applications(applications)
    return details(entry)


@mcp.tool
def edit_details(entry_id: str, title: str | None = None,
                 company: str | None = None, location: str | None = None,
                 url: str | None = None, published: str | None = None,
                 contact: str | None = None) -> dict:
    """Correct the details of an entry: its title, company, place or link.

    Args:
        entry_id: Id of the entry.
        title: New title, or null to keep it.
        company: New company, or null to keep it.
        location: New location, or null to keep it.
        url: New link, or null to keep it.
        published: New ISO publication date; empty clears it, null keeps it.
        contact: New contact person; empty clears it, null keeps it.

    Returns:
        The changed entry in full.
    """
    given = {"title": title, "company": company, "location": location,
             "url": url, "published": published, "contact": contact}
    changes = {field: value.strip() for field, value in given.items()
               if value is not None}
    emptied = [field for field in entries.REQUIRED_FIELDS
               if changes.get(field) == ""]
    if emptied:
        raise ToolError(f"These cannot be empty: {', '.join(emptied)}.")
    check_date(changes.get("published", ""), "published")
    applications = tracker.load_applications()
    entry = find(applications, entry_id, "entry")
    for field in DETAIL_FIELDS:
        if field in changes:
            setattr(entry, field, changes[field])
    tracker.save_applications(applications)
    return details(entry)


@mcp.tool
def generate_pdf(start: str = "", end: str = "") -> dict:
    """Compile the PDF summary of the efforts made within a period.

    The same summary the web interface's Generate PDF button produces, in
    German, for the Arbeitsagentur. An entry belongs in a period when an
    effort of your own falls inside it -- applying, an interview; an answer
    from the other side does not count. The file is overwritten each time.

    Args:
        start: Optional ISO date of the first day of the period; empty
            leaves it open.
        end: Optional ISO date of the last day; empty leaves it open.
            Both bounds are inclusive.

    Returns:
        The path of the PDF, the period it covers, and how many entries of
        each kind it holds.
    """
    check_date(start, "start")
    check_date(end, "end")
    if start and end and start > end:
        raise ToolError(f"start {start} lies after end {end}.")
    try:
        path = tracker.build_pdf(start, end)
    except (OSError, RuntimeError) as error:
        raise ToolError(f"The PDF could not be compiled: {error}")
    counts = {}
    for entry in tracker.load_applications():
        if entry.reportable and entry.changed_between(start, end):
            counts[entry.section] = counts.get(entry.section, 0) + 1
    return {"pdf": path, "start": start or "open", "end": end or "open",
            "entries": counts}


@mcp.tool(annotations=READ_ONLY)
def list_companies() -> list[dict]:
    """List the companies worth applying to, highest priority first.

    Returns:
        One dictionary per company: id, name, location, careers-page url,
        date added, and notes and priority where set.
    """
    return [company.to_dict() for company in
            sorted(companies.load_companies(), key=lambda c: c.sort_key)]


@mcp.tool
def add_company(name: str, location: str = "", url: str = "",
                notes: str = "", priority: Priority | None = None) -> dict:
    """Put a company on the list of companies worth applying to.

    Args:
        name: Name of the company.
        location: Where it is, or "remote".
        url: Link to the page listing its openings.
        notes: Why it is on the list, what to watch out for.
        priority: Optional priority: 1 high, 2 moderate, 3 low.

    Returns:
        The new company, including its id.
    """
    if not name.strip():
        raise ToolError("A company needs a name.")
    companies.add_company({"name": name.strip(), "location": location.strip(),
                           "url": url.strip(), "notes": notes.strip()},
                          priority)
    return companies.load_companies()[-1].to_dict()


@mcp.tool
def update_company(company_id: str, name: str | None = None,
                   location: str | None = None, url: str | None = None,
                   notes: str | None = None,
                   priority: Priority | None = None,
                   clear_priority: bool = False) -> dict:
    """Change the details of a company on the list.

    Args:
        company_id: Id of the company, as list_companies gives it.
        name: New name, or null to keep it.
        location: New location; empty clears it, null keeps it.
        url: New careers-page link; empty clears it, null keeps it.
        notes: New notes; empty clears them, null keeps them.
        priority: New priority: 1 high, 2 moderate, 3 low. Null keeps it.
        clear_priority: True to remove the priority instead.

    Returns:
        The changed company.
    """
    if name is not None and not name.strip():
        raise ToolError("A company needs a name.")
    saved = companies.load_companies()
    company = find(saved, company_id, "company")
    fields = {field: value.strip() for field, value
              in (("name", name), ("location", location), ("url", url),
                  ("notes", notes)) if value is not None}
    company.update(fields, None if clear_priority
                   else priority or company.priority)
    companies.save_companies(saved)
    return company.to_dict()


if __name__ == "__main__":
    # config.json is looked up relative to the working directory, and an
    # assistant may start the server from anywhere.
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    mcp.run(show_banner=False)
