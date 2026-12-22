# Load report

*Written by `sfp` on 2026-12-22 10:42 UTC.*

Each file was uploaded to an internal stage and loaded with COPY INTO (ON_ERROR = ABORT_STATEMENT, so a single bad row stops the load). Row counts are checked against the number of data lines in each file.

| table | file | sha256 | rows_in_file | rows_loaded | copy_status | match |
| --- | --- | --- | --- | --- | --- | --- |
| raw.courses | courses.csv | 4f16eee7454b15e1... | 22 | 22 | LOADED | True |
| raw.assessments | assessments.csv | 9ce92381e4a0ac45... | 206 | 206 | LOADED | True |
| raw.vle | vle.csv | d7a146497edd0e47... | 6364 | 6364 | LOADED | True |
| raw.student_info | studentInfo.csv | 815fbc3e2de29f79... | 32593 | 32593 | LOADED | True |
| raw.student_registration | studentRegistration.csv | bbc87a0de1fe2a9e... | 32593 | 32593 | LOADED | True |
| raw.student_assessment | studentAssessment.csv | b1839e17618a5de3... | 173912 | 173912 | LOADED | True |
| raw.student_vle | studentVle.csv | 52668253d876c5be... | 10655280 | 10655280 | LOADED | True |
