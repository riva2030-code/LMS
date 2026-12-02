# Library Management System

A desktop library manager built with Python and [Flet](https://flet.dev). Manage books and members, issue books for a chosen number of days, and track overdue books and fines.

## Features

- **Dashboard**: book titles, members, currently issued, overdue count, pending fines
- **Books**: add, search and delete books, with copies and availability
- **Members**: add and delete members, see how many books each has borrowed
- **Issue & Return**: choose how many days a member can keep a book (1-60), see the return date before issuing, and get the fine calculated automatically on return

## Requirements

- Python 3.9+
- Flet

## Run

```bash
pip install -r requirements.txt
python library_app.py
```

Data is saved automatically to `library_data.json` next to the script (created on first run).

## Settings

Edit these constants at the top of `library_app.py`:

| Constant | Meaning | Default |
|---|---|---|
| `LOAN_DAYS` | Default days a book can be kept | 14 |
| `MAX_LOAN_DAYS` | Longest loan period allowed | 60 |
| `FINE_PER_DAY` | Fine per late day (Rs) | 5 |
