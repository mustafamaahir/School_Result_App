# backend/utils/groq_agent.py

import os
from typing import List, Union, Dict, Any
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY is missing. Set it in your .env file or environment variables.")

client = Groq(api_key=GROQ_API_KEY)

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

TEST_MAX = 30
EXAM_MAX = 70


def _trim_to_sentence(text: str) -> str:
    """If text ends mid-sentence, cut back to the last complete sentence."""
    text = text.strip()
    if not text or text[-1] in ".!?\"'":
        return text
    cut = max(text.rfind(". "), text.rfind("! "), text.rfind("? "), text.rfind(".\n"))
    return text[:cut + 1] if cut > 0 else text


def _ask(system_prompt: str, prompt: str, max_tokens: int = 2500) -> str:
    """Call Groq; retry once with a bigger limit if the output hit the token limit."""
    content = ""
    for limit in (max_tokens, max_tokens * 2):
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            max_tokens=limit,
            temperature=0.6,
            top_p=0.9,
            reasoning_effort="low",
        )
        choice = response.choices[0]
        content = (choice.message.content or "").strip()
        if content and choice.finish_reason != "length":
            return content
    return _trim_to_sentence(content) or "The model returned an empty response."


def generate_student_report(results: List[Union[Dict[str, Any], Any]]) -> str:
    if not results:
        return "No results available to generate a report."

    terms_data = {}
    student_name = None
    term_order = {"First Term": 1, "Second Term": 2, "Third Term": 3}

    for r in results:
        get = lambda k: getattr(r, k, None) or (r.get(k) if isinstance(r, dict) else None)

        name = get("name")
        subject = get("subject")
        percentage = get("percentage")
        test_score = get("test_score")
        exam_score = get("exam_score")
        term = get("term")
        session = get("session")
        total_subjects = get("total_subjects")

        if not student_name and name:
            student_name = name

        if term not in terms_data:
            terms_data[term] = {
                "subjects": [], "scores": [], "tests": [], "exams": [],
                "total_subjects": total_subjects, "session": session
            }

        if subject and percentage is not None:
            if test_score is not None and exam_score is not None:
                terms_data[term]["subjects"].append(
                    f"{subject}: Test {test_score}/{TEST_MAX}, Exam {exam_score}/{EXAM_MAX}, Total {percentage}%"
                )
                terms_data[term]["tests"].append(test_score / TEST_MAX * 100)
                terms_data[term]["exams"].append(exam_score / EXAM_MAX * 100)
            else:
                terms_data[term]["subjects"].append(f"{subject}: {percentage}%")
            terms_data[term]["scores"].append(percentage)

    sorted_terms = sorted(terms_data.keys(), key=lambda t: term_order.get(t, 0))
    current_term = sorted_terms[-1]  # latest term only
    full_report = []

    system_prompt = """You are an experienced academic advisor with expertise in educational psychology, Arabic and Islamic studies (PhD) and student development.
Provide insightful, honest, encouraging, and practical academic performance analyses.
STRICT RULES:
- Plain text only. No markdown, no asterisks, no bold, no bullet points, no symbols.
- Write in full professional paragraphs only.
- Never start a line with *, **, #, or -.
- Reference actual subject names and scores in your analysis.
- Always finish every paragraph and end with a complete concluding sentence."""

    # --- Report for the CURRENT term only ---
    data = terms_data[current_term]
    scores = data["scores"]
    total_subj = data["total_subjects"] or len(scores)
    avg = sum(scores) / total_subj if total_subj else 0
    highest = max(scores) if scores else 0
    lowest = min(scores) if scores else 0
    session = data["session"] or ""
    tests, exams = data["tests"], data["exams"]

    if tests and exams:
        test_exam_summary = (
            f"Average Test Performance: {sum(tests) / len(tests):.1f}% of test marks\n"
            f"Average Exam Performance: {sum(exams) / len(exams):.1f}% of exam marks\n"
        )
    else:
        test_exam_summary = ""

    prompt = f"""Write a medium-length academic performance report (about 350 to 450 words) for {student_name or 'the student'} for {current_term} ({session}).

Performance Summary:
Average Score: {avg:.1f}%
Highest Score: {highest}%
Lowest Score: {lowest}%
{test_exam_summary}
Subject Scores (Test is out of {TEST_MAX}, Exam is out of {EXAM_MAX}):
{chr(10).join(data['subjects'])}

Cover the following in flowing paragraphs:
1. Overall performance and general academic standing for this term.
2. Subject strengths, meaning subjects where the total score is 70% and above.
3. Areas needing improvement, meaning subjects below 50%.
4. Test versus exam: compare test and exam performance, pointing out subjects where the exam was much weaker or much stronger than the test, using actual scores.
5. Two or three specific practical recommendations for weaker subjects.
6. A short encouraging closing sentence.

Do not use bullet points, markdown, asterisks, dashes, or bold text. Write everything in plain paragraphs and make sure the report is complete."""

    try:
        term_report = _ask(system_prompt, prompt)
    except Exception as e:
        term_report = f"Unable to generate report for this term. Error: {str(e)}"

    full_report.append(
        f"{'=' * 50}\n"
        f"{current_term.upper()} - {session}\n"
        f"{'=' * 50}\n\n"
        f"{term_report}"
    )

    # --- Comparison: only from the second term onward ---
    if len(sorted_terms) > 1:
        comparison_lines = []
        for term in sorted_terms:
            d = terms_data[term]
            s = d["scores"]
            t_subj = d["total_subjects"] or len(s)
            t_avg = sum(s) / t_subj if t_subj else 0

            extra = ""
            if d["tests"] and d["exams"]:
                extra = (
                    f", Test {sum(d['tests']) / len(d['tests']):.1f}%, "
                    f"Exam {sum(d['exams']) / len(d['exams']):.1f}%"
                )

            comparison_lines.append(
                f"{term}: Average {t_avg:.1f}%, Highest {max(s)}%, Lowest {min(s)}%{extra}"
            )

        comparison_prompt = f"""Write a short comparison (about 200 to 300 words) of the academic performance of {student_name or 'the student'} across the following terms:

{chr(10).join(comparison_lines)}

Cover the following in flowing paragraphs:
1. Overall trend: is the student improving, declining, or consistent across terms?
2. Whether test and exam performance are moving together or diverging across terms.
3. What the overall trajectory means for the student.
4. A strong motivating closing statement.

Do not use bullet points, markdown, asterisks, dashes, or bold text. Write everything in plain paragraphs and make sure the comparison is complete."""

        try:
            comparison_report = _ask(
                "You are an experienced academic advisor providing cross-term performance comparison. Plain text only, no markdown, no bold, no bullet points. Always finish every paragraph.",
                comparison_prompt,
                max_tokens=2000,
            )
            full_report.append(
                f"{'=' * 50}\n"
                f"CROSS-TERM COMPARISON\n"
                f"{'=' * 50}\n\n"
                f"{comparison_report}"
            )
        except Exception:
            pass

    return "\n\n".join(full_report)