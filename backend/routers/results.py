# backend/routers/results.py
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session
import pandas as pd
from io import BytesIO
from database import get_db
import models
import statistics
import re
from utils.groq_agent import generate_student_report

router = APIRouter(prefix="/results", tags=["Results"])

def get_current_session(db: Session):
    """Newest session in the database, e.g. '2026/2027'."""
    sessions = [
        s for (s,) in db.query(models.StudentResult.session).distinct().all()
        if s and s != "Unknown Session"
    ]
    return max(sessions) if sessions else None

@router.post("/upload")
async def upload_results(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """
    Upload CSV/XLSX of results.
    Deletes results from previous sessions before inserting new session.
    """
    try:
        contents = await file.read()
        filename = file.filename.lower()
        buf = BytesIO(contents)

        # --- Extract term and session from filename ---
        term_match = re.search(r"(first|second|third)[_\s-]*term", filename, re.IGNORECASE)
        session_match = re.search(r"(\d{4})[_\s-]*(\d{4})", filename)

        term = term_match.group(1).capitalize() + " Term" if term_match else "Unknown Term"
        session = f"{session_match.group(1)}/{session_match.group(2)}" if session_match else "Unknown Session"

        # --- Load file content ---
        if filename.endswith(".csv"):
            df = pd.read_csv(buf)
        elif filename.endswith((".xlsx", ".xls")):
            df = pd.read_excel(buf)
        else:
            raise HTTPException(status_code=400, detail="Unsupported file format. Use CSV or Excel (.xlsx/.xls)")

        # --- Check for required columns ---
        required_cols = {"Student Name", "Class", "Subject", "Test", "Exam"}
        missing = required_cols - set(df.columns)
        if missing:
            raise HTTPException(status_code=400, detail=f"Missing columns: {', '.join(missing)}")

        df[["Test", "Exam"]] = (
            df[["Test", "Exam"]]
            .apply(pd.to_numeric, errors="coerce")
            .fillna(0)
        )

        records_added = 0
        mismatched_students = []
        teacher_id = None

        # --- Handle term ---
        if term_match:
            term_text = term_match.group(1).lower()
            term_map = {"1st": "First Term", "first": "First Term",
                        "2nd": "Second Term", "second": "Second Term",
                        "3rd": "Third Term", "third": "Third Term"}
            term = term_map.get(term_text, "Unknown Term")
        else:
            term = "Unknown Term"

        # --- Handle session ---
        if session_match:
            yr1, yr2 = session_match.groups()
            if len(yr2) == 2:
                yr2 = "20" + yr2
            session = f"{yr1}/{yr2}"
        else:
            session = "Unknown Session"
        
        # --- Require a recognised term and session ---
        if term == "Unknown Term" or session == "Unknown Session":
            raise HTTPException(
            status_code=400,
            detail="Filename must contain the term and session, e.g. First_Term_2025_2026.xlsx"
    )

        # --- Re-upload: replace only this same term + session ---
        replaced = (
            db.query(models.StudentResult)
            .filter(
            models.StudentResult.term == term,
            models.StudentResult.session == session
    )
            .delete(synchronize_session=False)
)

        # --- Insert results into database ---
        for _, row in df.iterrows():
            try:
                name = str(row["Student Name"]).strip()
                student_class = str(row["Class"]).strip()
                subject = str(row["Subject"]).strip()
                test_score = float(row["Test"])
                exam_score = float(row["Exam"])
                percentage = test_score + exam_score
            except Exception:
                continue

            user = (
                db.query(models.User)
                .filter(
                    (models.User.username.ilike(name)) |
                    (models.User.full_name.ilike(name))
                )
                .first()
            )

            student_id = user.id if user else None
            if not user:
                mismatched_students.append(name)

            new_result = models.StudentResult(
                name=name,
                student_class=student_class,
                subject=subject,
                test_score=test_score,
                exam_score=exam_score,
                percentage=percentage,
                student_id=student_id,
                teacher_id=teacher_id,
                term=term,
                session=session,
            )

            db.add(new_result)
            records_added += 1

        db.commit()
        db.close()

        msg = f"{records_added} results uploaded successfully for {term} ({session})."
        if mismatched_students:
            msg += f" {len(mismatched_students)} names not matched: {', '.join(mismatched_students[:5])}..."
        if replaced:
            msg += f" {replaced} existing rows for this term were replaced."

        return {"message": msg, "term": term, "session": session, "records_added": records_added}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/myResults")
def get_student_result(username: str = None, db: Session = Depends(get_db)):
    if not username:
        raise HTTPException(status_code=400, detail="username query parameter is required")

    user = db.query(models.User).filter(models.User.username == username).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Link unlinked rows that exactly match this student's name
    if user.full_name:
        unlinked = db.query(models.StudentResult).filter(
            models.StudentResult.student_id.is_(None),
            models.StudentResult.name.ilike(user.full_name.strip())
        ).all()
        for r in unlinked:
            r.student_id = user.id
        if unlinked:
            db.commit()

    current_session = get_current_session(db)

    results = db.query(models.StudentResult).filter(
        models.StudentResult.student_id == user.id,
        models.StudentResult.session == current_session
    ).all()

    if not results:
        return {"results": [], "academic_analysis": None}

    term_positions = {}
    results_data = []

    term_order = {"First Term": 1, "Second Term": 2, "Third Term": 3}
    pairs = sorted(
        {(r.session, r.term) for r in results},
        key=lambda p: (p[0], term_order.get(p[1], 0))
    )
    latest_session, latest_term = pairs[-1]

    def ordinal(n):
        return "%d%s" % (
            n,
            "tsnrhtdd"[(n // 10 % 10 != 1) * (n % 10 < 4) * n % 10::4]
        ) if n else ""

    for session, term in pairs:
        term_results = [r for r in results if r.session == session and r.term == term]
        if not term_results:
            continue

        student_class = term_results[0].student_class

        base_filter = [
            models.StudentResult.student_class == student_class,
            models.StudentResult.term == term,
            models.StudentResult.session == session,
        ]

        class_students = (
            db.query(models.StudentResult.student_id)
            .filter(*base_filter)
            .distinct()
            .all()
        )

        max_subjects = (
            db.query(func.count(func.distinct(models.StudentResult.subject)))
            .filter(*base_filter)
            .group_by(models.StudentResult.student_id)
            .all()
        )
        max_subject_count = max([count for (count,) in max_subjects]) if max_subjects else 1

        class_average_map = {}
        for (sid,) in class_students:
            if sid is None:
                continue
            scores = db.query(models.StudentResult).filter(
                models.StudentResult.student_id == sid, *base_filter
            ).all()
            if scores:
                total = sum([s.percentage for s in scores])
                class_average_map[sid] = total / max_subject_count

        sorted_avgs = sorted(class_average_map.values(), reverse=True)
        student_avg = class_average_map.get(user.id)
        position = next(
            (i + 1 for i, avg in enumerate(sorted_avgs) if abs(avg - student_avg) < 0.0001),
            None
        ) if student_avg is not None else None

        term_positions[f"{session}|{term}"] = {
            "position": position,
            "position_label": ordinal(position),
            "average_score": student_avg,
            "subjects_taken": len(term_results),
            "total_subjects": max_subject_count,
            "total_students": len(class_average_map)
        }

        subjects_in_class = (
            db.query(models.StudentResult.subject)
            .filter(*base_filter)
            .distinct()
            .all()
        )

        class_subject_stats = {}
        for (subject,) in subjects_in_class:
            subject_scores = [
                r.percentage
                for r in db.query(models.StudentResult)
                .filter(*base_filter, models.StudentResult.subject == subject)
                .all()
            ]
            if subject_scores:
                class_subject_stats[subject] = {
                    "min": min(subject_scores),
                    "max": max(subject_scores),
                    "median": statistics.median(subject_scores)
                }

        for r in term_results:
            results_data.append({
                "name": r.name,
                "student_class": r.student_class,
                "subject": r.subject,
                "test_score": r.test_score,
                "exam_score": r.exam_score,
                "percentage": r.percentage,
                "term": r.term,
                "session": r.session,
                "total_subjects": max_subject_count,
                "subjects_taken": len(term_results),
                "min_score_in_class": class_subject_stats.get(r.subject, {}).get("min", 0),
                "max_score_in_class": class_subject_stats.get(r.subject, {}).get("max", 0),
                "median_score_in_class": class_subject_stats.get(r.subject, {}).get("median", 0)
            })

    # Academic analysis: latest session only (current term + comparison within that session)
    academic_analysis = None
    try:
        latest_data = [r for r in results_data if r["session"] == latest_session]
        academic_analysis = generate_student_report(latest_data)
    except Exception as e:
        print(f"Report generation error: {e}")
        academic_analysis = None

    return {
        "results": results_data,
        "academic_analysis": academic_analysis,
        "student_name": user.full_name or user.username,
        "term_positions": term_positions,
        "latest_term": latest_term,
        "latest_session": latest_session
    }


@router.get("/all")
def get_all_results(db: Session = Depends(get_db)):
    """Returns the current session's results for admin analytics."""
    current_session = get_current_session(db)
    if not current_session:
        raise HTTPException(status_code=404, detail="No results found")

    results = db.query(models.StudentResult).filter(
        models.StudentResult.session == current_session
    ).all()
    if not results:
        raise HTTPException(status_code=404, detail="No results found")

    return [
        {
            "id": r.id,
            "name": r.name,
            "student_class": r.student_class,
            "subject": r.subject,
            "percentage": r.percentage,
            "term": r.term,
            "session": r.session,
        }
        for r in results
    ]


@router.get("/class/{class_name}")
def get_class_results(class_name: str, db: Session = Depends(get_db)):
    current_session = get_current_session(db)
    results = db.query(models.StudentResult).filter(
        models.StudentResult.student_class == class_name,
        models.StudentResult.session == current_session
).all()
    if not results:
        return []

    out = []
    for r in results:
        out.append({
            "id": r.id,
            "name": r.name,
            "student_class": r.student_class,
            "subject": r.subject,
            "percentage": r.percentage
        })
    return out