import csv
import json
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

from dotenv import load_dotenv
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page, sync_playwright
import yagmail


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")
EMAIL_USER = os.getenv("EMAIL_USER")
EMAIL_PASS = os.getenv("EMAIL_PASS")
RECOMMENDED_JOBS_URL = "https://www.naukri.com/mnjuser/recommendedjobs"
JOB_SOURCE_TABS = ("Applies", "Profile", "Preferences", "You might like")
APPLICATION_PROFILE_PATH = PROJECT_ROOT / "application_profile.json"
AUTH_STATE_PATH = PROJECT_ROOT / "auth.json"
RESUME_PATH = PROJECT_ROOT / "resume.pdf"
LOG_PATH = PROJECT_ROOT / "logs" / "applied_jobs.csv"


def send_email(applied_count: int) -> None:
    yag = yagmail.SMTP(EMAIL_USER, EMAIL_PASS)
    yag.send(
        to=EMAIL_USER,
        subject="Naukri Auto Apply Report",
        contents=f"Automation finished: {applied_count} jobs applied today.",
    )


def log_applied_jobs(count: int) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), count])


def load_application_answers(path: Path = APPLICATION_PROFILE_PATH) -> dict:
    with path.open(encoding="utf-8") as file:
        profile = json.load(file)

    answers = profile.get("answers")
    if not isinstance(answers, dict):
        raise ValueError(
            f"{path} must contain an 'answers' object with form labels and answers."
        )
    return answers


def load_recruiter_answers(path: Path = APPLICATION_PROFILE_PATH) -> dict:
    with path.open(encoding="utf-8") as file:
        profile = json.load(file)

    answers = profile.get("recruiter_questions", {})
    if not isinstance(answers, dict):
        raise ValueError(
            f"{path} must contain a 'recruiter_questions' object."
        )
    return answers


def record_unanswered_recruiter_question(
    question: str, path: Path = APPLICATION_PROFILE_PATH
) -> None:
    with path.open(encoding="utf-8") as file:
        profile = json.load(file)

    answers = profile.setdefault("recruiter_questions", {})
    if not isinstance(answers, dict):
        raise ValueError(
            f"{path} must contain a 'recruiter_questions' object."
        )
    if find_answer([question], answers) is not None:
        return
    if question in answers:
        return

    answers[question] = ""
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    try:
        with temporary_path.open("w", encoding="utf-8") as file:
            json.dump(profile, file, indent=2, ensure_ascii=False)
            file.write("\n")
        temporary_path.replace(path)
    except OSError:
        if temporary_path.exists():
            temporary_path.unlink()
        raise


def normalize_label(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def find_answer(keys: list[str], answers: dict):
    normalized_answers = {
        normalize_label(str(key)): value for key, value in answers.items()
    }
    for key in keys:
        value = normalized_answers.get(normalize_label(key))
        if value is not None and value != "":
            return value
    return None


def field_metadata(field: Locator) -> dict:
    return field.evaluate(
        """element => {
            const labels = Array.from(element.labels || [])
                .map(label => label.innerText.trim())
                .filter(Boolean);
            const labelledBy = (element.getAttribute("aria-labelledby") || "")
                .split(/\\s+/)
                .map(id => document.getElementById(id)?.innerText.trim())
                .filter(Boolean);
            const fieldset = element.closest("fieldset");
            const legend = fieldset?.querySelector("legend")?.innerText.trim() || "";
            return {
                type: element.tagName.toLowerCase() === "input"
                    ? element.type.toLowerCase()
                    : element.tagName.toLowerCase(),
                name: element.name || "",
                id: element.id || "",
                label: [...labels, ...labelledBy].join(" "),
                legend,
                placeholder: element.getAttribute("placeholder") || "",
                required: element.required ||
                    element.getAttribute("aria-required") === "true",
                value: element.type === "checkbox" || element.type === "radio"
                    ? element.checked
                    : element.value || ""
            };
        }"""
    )


def fill_application_fields(page: Page, answers: dict) -> list[str]:
    missing_required = []
    fields = page.locator(
        "input:not([type='hidden']):not([type='submit']):not([type='button']), "
        "textarea, select"
    )
    processed_radio_groups = set()

    for index in range(fields.count()):
        field = fields.nth(index)
        if not field.is_visible() or field.is_disabled():
            continue

        metadata = field_metadata(field)
        field_type = metadata["type"]
        if field_type == "file":
            if metadata["value"]:
                continue
            file_label = normalize_label(
                " ".join([metadata["label"], metadata["name"], metadata["id"]])
            )
            if any(word in file_label for word in ("resume", "cv")) and RESUME_PATH.is_file():
                field.set_input_files(str(RESUME_PATH.resolve()))
            elif metadata["required"]:
                missing_required.append(
                    metadata["label"] or metadata["name"] or metadata["id"] or "file upload"
                )
            continue

        if field_type == "radio":
            group = metadata["name"] or metadata["legend"] or metadata["id"]
            if group in processed_radio_groups:
                continue
            processed_radio_groups.add(group)
            answer = find_answer(
                [metadata["legend"], metadata["name"], metadata["label"]],
                answers,
            )
            options = page.locator(f"input[type='radio'][name={json.dumps(group)}]")
            selected = options.locator(":checked").count() > 0
            if answer is not None:
                for option_index in range(options.count()):
                    option = options.nth(option_index)
                    option_meta = field_metadata(option)
                    if normalize_label(str(answer)) in {
                        normalize_label(str(option.get_attribute("value") or "")),
                        normalize_label(option_meta["label"]),
                    }:
                        option.check()
                        selected = True
                        break
            if not selected and metadata["required"]:
                missing_required.append(
                    metadata["legend"] or metadata["name"] or "required choice"
                )
            continue

        answer = find_answer(
            [
                metadata["label"],
                metadata["legend"],
                metadata["name"],
                metadata["id"],
                metadata["placeholder"],
            ],
            answers,
        )

        if field_type == "checkbox":
            if isinstance(answer, bool):
                field.set_checked(answer)
            elif answer is not None:
                option_value = normalize_label(str(answer))
                if option_value in {
                    normalize_label(str(field.get_attribute("value") or "")),
                    normalize_label(metadata["label"]),
                }:
                    field.check()
            if metadata["required"] and not field.is_checked():
                missing_required.append(
                    metadata["label"] or metadata["name"] or "required checkbox"
                )
            continue

        current_value = metadata["value"]
        if field_type == "select" and current_value:
            selected_label = field.locator("option:checked").inner_text().strip()
            if normalize_label(selected_label) in {"select", "pleaseselect", "choose", "chooseone"}:
                current_value = ""
        if answer is not None and not current_value:
            if field_type == "select":
                field.select_option(label=str(answer))
            else:
                field.fill(str(answer))

        if metadata["required"] and not (current_value or answer):
            missing_required.append(
                metadata["label"] or metadata["name"] or metadata["id"] or "required field"
            )

    return missing_required


def application_confirmed(page: Page) -> bool:
    success_text = re.compile(
        r"application (?:submitted|sent|received)|successfully applied|"
        r"you have applied|already applied",
        re.IGNORECASE,
    )
    success_message = page.get_by_text(success_text).first
    if success_message.count() and success_message.is_visible():
        return True
    applied_status = page.get_by_text("Applied", exact=True).first
    if applied_status.count() and applied_status.is_visible():
        return True
    applied_button = page.get_by_role(
        "button", name=re.compile(r"^Applied$", re.IGNORECASE)
    ).first
    return applied_button.count() > 0 and applied_button.is_visible()


def recruiter_questions_unanswered(page: Page) -> bool:
    prompt = page.get_by_text(
        re.compile(
            r"answer all the recruiter'?s questions",
            re.IGNORECASE,
        )
    ).first
    return prompt.count() > 0 and prompt.is_visible()


def answer_recruiter_questions(page: Page, answers: dict) -> bool:
    chatbot = page.locator(".chatbot_Drawer")
    if not chatbot.count() or not chatbot.is_visible():
        return False

    for _ in range(10):
        if application_confirmed(page):
            return True
        if not chatbot.is_visible():
            return application_confirmed(page)

        options = chatbot.locator(
            ".singleselect-radiobutton input[type='radio']"
        )
        for _ in range(20):
            if options.count():
                break
            if not chatbot.is_visible():
                return application_confirmed(page)
            page.wait_for_timeout(250)
        if not options.count():
            print("Recruiter question has no supported answer choices.")
            return False

        questions = chatbot.locator(".chatbot_MessageContainer .botItem")
        if not questions.count():
            print("Could not identify the current recruiter question.")
            return False

        question = questions.last.inner_text().strip()
        answer = find_answer([question], answers)
        if answer is None:
            record_unanswered_recruiter_question(question)
            print(
                f"Added recruiter question {question!r} with a blank answer "
                "to application_profile.json; leaving it unanswered."
            )
            return False

        wanted = normalize_label(str(answer))
        matched_option = None
        for index in range(options.count()):
            option = options.nth(index)
            option_value = normalize_label(
                str(option.get_attribute("value") or "")
            )
            option_id = option.get_attribute("id") or ""
            label = chatbot.locator(
                f"label[for={json.dumps(option_id)}]"
            ).first
            label_text = label.inner_text().strip() if label.count() else ""
            if wanted in {option_value, normalize_label(label_text)}:
                matched_option = (option, label)
                break

        if matched_option is None:
            print(
                f"Configured answer {answer!r} is not an option for "
                f"recruiter question {question!r}."
            )
            return False

        option, label = matched_option
        if not option.is_checked():
            if label.count() and label.is_visible():
                label.click()
            else:
                option.check(force=True)

        save_button = chatbot.locator(".sendMsg").first
        if (
            not save_button.count()
            or not save_button.is_visible()
            or "disabled"
            in (save_button.locator("xpath=..").get_attribute("class") or "")
        ):
            print(f"Could not enable Save for recruiter question {question!r}.")
            return False

        previous_questions = questions.count()
        save_button.click()
        page.wait_for_timeout(1800)

        if application_confirmed(page):
            return True
        if not chatbot.is_visible():
            try:
                page.get_by_text("Applied", exact=True).first.wait_for(
                    state="visible",
                    timeout=8000,
                )
            except PlaywrightError:
                pass
            return application_confirmed(page)

        next_options = chatbot.locator(
            ".singleselect-radiobutton input[type='radio']"
        )
        next_questions = chatbot.locator(".chatbot_MessageContainer .botItem")
        if (
            next_options.count()
            and next_questions.count() <= previous_questions
            and next_questions.last.inner_text().strip() == question
        ):
            print(f"Naukri did not advance after saving answer to {question!r}.")
            return False

    print("Too many recruiter questions; application was not confirmed.")
    return False


def has_application_fields(page: Page, answers: dict) -> bool:
    fields = page.locator(
        "input:not([type='hidden']):not([type='submit']):not([type='button']), "
        "textarea, select"
    )
    for index in range(fields.count()):
        field = fields.nth(index)
        if not field.is_visible() or field.is_disabled():
            continue
        metadata = field_metadata(field)
        if metadata["type"] == "search":
            continue
        if metadata["required"] or find_answer(
            [
                metadata["label"],
                metadata["legend"],
                metadata["name"],
                metadata["id"],
                metadata["placeholder"],
            ],
            answers,
        ) is not None:
            return True
    return False


def ensure_naukri_page_available(page: Page) -> None:
    title = page.title()
    body_text = page.locator("body").inner_text(timeout=5000)
    if "access denied" in title.casefold() or "don't have permission to access" in body_text.casefold():
        raise RuntimeError(
            "Naukri denied access to this page. No jobs were processed; "
            "check access in a normal browser and try again later."
        )


def complete_application(
    page: Page, answers: dict, recruiter_answers: dict
) -> bool:
    form_action_pattern = re.compile(
        r"^(?:Submit(?: Application)?|Send Application|Continue|Next)$",
        re.IGNORECASE,
    )
    apply_form_action_pattern = re.compile(r"^Apply(?: Now)?$", re.IGNORECASE)

    for _ in range(6):
        if application_confirmed(page):
            return True
        chatbot = page.locator(".chatbot_Drawer")
        if chatbot.count() and chatbot.is_visible():
            return answer_recruiter_questions(page, recruiter_answers)
        if recruiter_questions_unanswered(page):
            try:
                chatbot.wait_for(state="visible", timeout=8000)
            except PlaywrightError:
                print(
                    "Naukri requires recruiter-question answers, but the "
                    "question panel did not load. The application was not confirmed."
                )
                return False
            return answer_recruiter_questions(page, recruiter_answers)

        form_controls = page.locator(
            "form:visible input:visible, form:visible textarea:visible, "
            "form:visible select:visible, [role='dialog']:visible input:visible, "
            "[role='dialog']:visible textarea:visible, [role='dialog']:visible select:visible"
        )
        if not form_controls.count() and not has_application_fields(page, answers):
            return application_confirmed(page)

        missing_required = fill_application_fields(page, answers)
        if missing_required:
            print(
                "Skipping application; answers are missing for required fields: "
                + ", ".join(missing_required)
            )
            return False

        action = page.get_by_role("button", name=form_action_pattern).first
        if not action.count():
            action = page.get_by_role("button", name=apply_form_action_pattern).first
        if not action.count():
            action = page.locator("input[type='submit']:visible").first
        if not action.count() or not action.is_visible() or action.is_disabled():
            return application_confirmed(page)

        action.click()
        page.wait_for_timeout(1500)

    print("Application did not reach a confirmation after six form steps.")
    return application_confirmed(page)


def recommended_job_urls(page: Page) -> list[str]:
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(3000)
    ensure_naukri_page_available(page)

    urls = []
    seen = set()

    def collect_visible_job_links():
        links = page.locator("a[href*='job-listings'], a[href*='/job/']")
        for link_index in range(links.count()):
            href = links.nth(link_index).get_attribute("href")
            if href:
                job_url = urljoin(page.url, href)
                if job_url not in seen:
                    seen.add(job_url)
                    urls.append(job_url)

    tabs = page.locator(".tab-list-item")
    tab_names = [
        tabs.nth(index).inner_text().strip()
        for index in range(tabs.count())
    ]
    for tab_name in JOB_SOURCE_TABS:
        tab_index = next(
            (
                index for index, label in enumerate(tab_names)
                if label.casefold().startswith(tab_name.casefold())
            ),
            None,
        )
        if tab_index is None:
            raise RuntimeError(
                f"Could not find the {tab_name!r} job-source tab on {page.url!r}."
            )

        tabs.nth(tab_index).click()
        page.wait_for_timeout(1200)
        ensure_naukri_page_available(page)
        active_tab = page.locator(".tab-list-active").first
        if (
            not active_tab.count()
            or not active_tab.inner_text().strip().casefold().startswith(
                tab_name.casefold()
            )
        ):
            raise RuntimeError(f"Naukri did not open the {tab_name!r} tab.")

        unchanged_rounds = 0
        previous_height = 0
        for _ in range(20):
            collect_visible_job_links()
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(800)
            current_height = page.evaluate("document.body.scrollHeight")
            if current_height == previous_height:
                unchanged_rounds += 1
                if unchanged_rounds >= 3:
                    break
            else:
                unchanged_rounds = 0
                previous_height = current_height

        collect_visible_job_links()
        cards = page.locator(".jobTuple[data-job-id]")
        print(f"Collecting jobs from {tab_name}: {cards.count()} cards found.")
        for index in range(cards.count()):
            title = cards.nth(index).locator(".title").first
            if not title.count() or not title.is_visible():
                continue
            try:
                with page.expect_popup(timeout=10000) as popup_info:
                    title.click()
                job_page = popup_info.value
                try:
                    job_page.wait_for_load_state("domcontentloaded")
                    ensure_naukri_page_available(job_page)
                    if job_page.url not in seen:
                        seen.add(job_page.url)
                        urls.append(job_page.url)
                finally:
                    job_page.close()
            except PlaywrightError as error:
                print(
                    f"Could not open {tab_name} job card {index + 1}: {error}"
                )

    return urls


def apply_in_section(
    page: Page, section_url: str, answers: dict, recruiter_answers: dict
) -> int:
    page.goto(section_url, wait_until="domcontentloaded")
    job_urls = recommended_job_urls(page)
    if not job_urls:
        raise RuntimeError(
            "No recommended-job links were found at "
            f"{page.url!r} (page title: {page.title()!r}). "
            "Check that you are logged in and Naukri is showing job-source tabs."
        )

    applied_count = 0
    for index, job_url in enumerate(job_urls, start=1):
        print(f"Checking recommended job {index} of {len(job_urls)}: {job_url}")
        try:
            page.goto(job_url, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            ensure_naukri_page_available(page)

            if application_confirmed(page):
                print("Already applied; skipping.")
                continue

            apply_button = page.get_by_role(
                "button", name=re.compile(r"^Apply(?: Now)?$", re.IGNORECASE)
            ).first
            try:
                apply_button.wait_for(state="visible", timeout=15000)
            except PlaywrightError:
                pass
            if not apply_button.count():
                apply_button = page.get_by_role(
                    "link", name=re.compile(r"^Apply(?: Now)?$", re.IGNORECASE)
                ).first
            if not apply_button.count() or not apply_button.is_visible():
                print("No Apply button found; skipping this job.")
                continue

            apply_button.click()
            for _ in range(30):
                chatbot = page.locator(".chatbot_Drawer")
                if (
                    (chatbot.count() and chatbot.is_visible())
                    or recruiter_questions_unanswered(page)
                    or application_confirmed(page)
                    or has_application_fields(page, answers)
                ):
                    break
                page.wait_for_timeout(500)
            if complete_application(page, answers, recruiter_answers):
                applied_count += 1
                print("Application confirmed.")
            else:
                print("Application was not confirmed; job was not counted.")
        except PlaywrightError as error:
            print(f"Could not process this job: {error}")

    return applied_count


def apply_jobs() -> int:
    answers = load_application_answers()
    recruiter_answers = load_recruiter_answers()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            context = browser.new_context(storage_state=str(AUTH_STATE_PATH))
            page = context.new_page()
            applied_count = apply_in_section(
                page, RECOMMENDED_JOBS_URL, answers, recruiter_answers
            )
            log_applied_jobs(applied_count)
            return applied_count
        finally:
            browser.close()


def main() -> None:
    count = apply_jobs()
    send_email(count)
    print(f"Finished. Confirmed applications: {count}.")


if __name__ == "__main__":
    main()
