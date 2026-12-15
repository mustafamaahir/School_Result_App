// src/components/UploadResults.jsx
import { useState } from "react";
import { uploadResults } from "../api/api";

export default function UploadResults() {
  const [file, setFile] = useState(null);
  const [message, setMessage] = useState("");
  const [isError, setIsError] = useState(false);
  const [loading, setLoading] = useState(false);

  const handleUpload = async (e) => {
    e.preventDefault();
    if (!file) {
      setIsError(true);
      return setMessage("Please select a file to upload.");
    }

    try {
      setLoading(true);
      setMessage("");
      const res = await uploadResults(file);
      setIsError(false);
      setMessage(res.data?.message || "Upload successful!");
    } catch (err) {
      setIsError(true);
      setMessage(
        err.response?.data?.detail || "Upload failed. Check server connection."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mx-auto" style={{ maxWidth: 560 }}>
      <div className="bg-white rounded shadow-sm p-3 p-md-4">
        <h3 className="mb-3">📤 Upload Results</h3>

        <p className="text-muted small mb-3">
          Columns: Student Name, Class, Subject, Test, Exam. Name the file with
          the term and session, e.g. First_Term_2025_2026.xlsx
        </p>

        {message && (
          <div className={`alert ${isError ? "alert-danger" : "alert-success"}`}>
            {message}
          </div>
        )}

        <form onSubmit={handleUpload}>
          <input
            type="file"
            className="form-control mb-3"
            accept=".xlsx,.xls,.csv"
            onChange={(e) => setFile(e.target.files[0])}
          />
          <button className="btn btn-success w-100" disabled={loading}>
            {loading ? "Uploading..." : "Upload"}
          </button>
        </form>
      </div>
    </div>
  );
}