# MedContext-audit

#### Video Demo: <URL>

#### Description:

MedContext-audit is a web application for reviewing corrupted contexts in medical question-answering data. It is built with Python, Flask, SQLite, HTML and Bootstrap. Each record has a question, an answer, an original context, a corrupted context and a corruption type. The corrupted context is a deliberately changed version of the original. A reviewer's job is to decide whether that change was done properly, and this application helps with that job.

The idea came from working on corrupted contexts for medical question answering. Checking them in a spreadsheet is slow, because two long passages sit in narrow cells and a changed word is easy to miss. It is also hard to keep track of which records are finished and which still need work. This project puts both passages side by side, marks the differences and saves the reviewer's decision.

Five corruption types are supported. Population Mismatch changes the group of people being studied. Intervention Mismatch changes the treatment or action being studied. Uncertainty makes a clear finding sound unsure. Evidence Removal takes away the information that supports the answer. Contradictory Evidence makes the context disagree with the original finding.

A user first registers and logs in. They then upload a CSV file with the columns question, answer, original_context, corrupted_context and corruption_type. The application checks the whole file before saving anything. If a column is missing, a required value is empty or a corruption type is unknown, it shows an error and saves no records. The corrupted context is allowed to be empty, because removing evidence can leave nothing behind.

The home page lists the user's records with their type and status, and it can be filtered to show pending, passed or needs-fix records. Opening a record shows the original and corrupted context next to each other, with differing words highlighted. The reviewer can write a note and mark the record as pass or needs fix. The application then moves to the next pending record.

The review page also shows automatic warnings. They appear when the two contexts are identical, when the corrupted context seems to state the answer directly, or when an Evidence Removal record has had no words removed. The dashboard counts total, pending, passed, needs-fix and flagged records for each corruption type. All records, with their status, notes and warnings, can be exported as a CSV file.

The main file, app.py, contains the routes, login handling, CSV validation, text comparison, warning rules, dashboard and export. The file schema.sql creates two tables, one for users and one for records. Each record stores the ID of its owner. In the templates folder, layout.html provides the shared page design and navigation, auth.html is used for both registration and login, index.html lists records, upload.html holds the upload form, review.html shows the comparison, and dashboard.html shows the counts. The file sample.csv contains made-up records for testing, and requirements.txt lists the Python package needed. To run the project, install the requirements and then use the flask run command.

SQLite was chosen because it needs no separate server and is enough for a small local tool. Text is compared word by word using Python's difflib library, which is easier to read than a comparison of single characters. Passwords are stored as hashes, never as plain text. Database queries use placeholders to prevent SQL injection, and forms carry a CSRF token so that another website cannot submit them for the user. Exported cells that begin like a spreadsheet formula are neutralised.

The warning rules only support a human reviewer and never decide the result. They compare words and simple patterns, so they do not understand medicine or meaning. A context can give away an answer in different words without being flagged, and a changed statement can be medically wrong while looking fine to the program. An absence of warnings therefore does not mean a record is correct. The application is intended for local use and does not give medical advice. All records in sample.csv are invented and contain no real research or patient data.
