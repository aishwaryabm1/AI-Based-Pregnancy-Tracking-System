from datetime import datetime, date
import os
import sqlite3
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file
from werkzeug.security import generate_password_hash, check_password_hash

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, 'instance', 'pregnancy_tracker.db')

app = Flask(__name__)
app.secret_key = 'change-this-secret-key'


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'user',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )''')
    cur.execute('''CREATE TABLE IF NOT EXISTS pregnancy_profiles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        age INTEGER,
        weight REAL,
        due_date TEXT,
        medical_history TEXT,
        emergency_contact TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )''')
    cur.execute('''CREATE TABLE IF NOT EXISTS health_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        record_date TEXT NOT NULL,
        weight REAL,
        bp_systolic INTEGER,
        bp_diastolic INTEGER,
        blood_sugar REAL,
        water_intake REAL,
        sleep_hours REAL,
        notes TEXT,
        risk_level TEXT,
        ai_recommendation TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )''')
    cur.execute('''CREATE TABLE IF NOT EXISTS appointments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        appointment_date TEXT NOT NULL,
        doctor_name TEXT,
        purpose TEXT,
        status TEXT DEFAULT 'Scheduled',
        FOREIGN KEY(user_id) REFERENCES users(id)
    )''')
    cur.execute('''CREATE TABLE IF NOT EXISTS doctor_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        doctor_id INTEGER NOT NULL,
        note TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(doctor_id) REFERENCES users(id)
    )''')

    # Demo doctor/admin accounts
    for name, email, role in [
        ('Admin', 'admin@example.com', 'admin'),
        ('Doctor', 'doctor@example.com', 'doctor')
    ]:
        cur.execute('SELECT id FROM users WHERE email=?', (email,))
        if not cur.fetchone():
            cur.execute('INSERT INTO users(name, email, password, role) VALUES(?,?,?,?)',
                        (name, email, generate_password_hash('123456'), role))
    conn.commit()
    conn.close()


def login_required(role=None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if 'user_id' not in session:
                flash('Please login first.', 'warning')
                return redirect(url_for('login'))
            if role and session.get('role') != role:
                flash('Access denied.', 'danger')
                return redirect(url_for('dashboard'))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def pregnancy_week(due_date_str):
    if not due_date_str:
        return None
    try:
        due = datetime.strptime(due_date_str, '%Y-%m-%d').date()
        conception_estimate = due.toordinal() - 280
        current_day = date.today().toordinal()
        week = max(1, min(40, (current_day - conception_estimate) // 7))
        return int(week)
    except Exception:
        return None


def ai_assessment(record):
    risk = 'Low'
    tips = []
    if record['bp_systolic'] and record['bp_systolic'] >= 140:
        risk = 'High'
        tips.append('High blood pressure detected. Consult a doctor immediately.')
    if record['bp_diastolic'] and record['bp_diastolic'] >= 90:
        risk = 'High'
        tips.append('Diastolic BP is above normal range. Medical review is recommended.')
    if record['blood_sugar'] and record['blood_sugar'] >= 140:
        risk = 'Medium' if risk != 'High' else risk
        tips.append('Blood sugar is high. Reduce sugary foods and consult your doctor.')
    if record['sleep_hours'] and record['sleep_hours'] < 6:
        risk = 'Medium' if risk == 'Low' else risk
        tips.append('Sleep is low. Aim for 7-9 hours of rest.')
    if record['water_intake'] and record['water_intake'] < 2:
        tips.append('Increase water intake to stay hydrated.')
    if not tips:
        tips.append('Health parameters look stable. Continue balanced diet and routine checkups.')
    return risk, ' '.join(tips)


@app.before_request
def setup_once():
    if not os.path.exists(DB_PATH):
        init_db()


@app.route('/')
def home():
    return render_template('index.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip().lower()
        password = request.form['password']
        confirm = request.form['confirm']
        if password != confirm:
            flash('Passwords do not match.', 'danger')
            return redirect(url_for('register'))
        conn = get_db()
        try:
            conn.execute('INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)',
                         (name, email, generate_password_hash(password), 'user'))
            conn.commit()
            flash('Registration successful. Please login.', 'success')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Email already exists.', 'danger')
        finally:
            conn.close()
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
        conn.close()
        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            session['name'] = user['name']
            session['role'] = user['role']
            if user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            if user['role'] == 'doctor':
                return redirect(url_for('doctor_dashboard'))
            return redirect(url_for('dashboard'))
        flash('Invalid email or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully.', 'success')
    return redirect(url_for('home'))


@app.route('/dashboard')
@login_required()
def dashboard():
    conn = get_db()
    profile = conn.execute('SELECT * FROM pregnancy_profiles WHERE user_id=?', (session['user_id'],)).fetchone()
    records = conn.execute('SELECT * FROM health_records WHERE user_id=? ORDER BY record_date DESC LIMIT 5', (session['user_id'],)).fetchall()
    appointments = conn.execute('SELECT * FROM appointments WHERE user_id=? ORDER BY appointment_date ASC LIMIT 5', (session['user_id'],)).fetchall()
    notes = conn.execute('''SELECT doctor_notes.*, users.name AS doctor_name FROM doctor_notes
                            JOIN users ON users.id=doctor_notes.doctor_id
                            WHERE doctor_notes.user_id=? ORDER BY doctor_notes.created_at DESC''', (session['user_id'],)).fetchall()
    conn.close()
    week = pregnancy_week(profile['due_date']) if profile else None
    return render_template('dashboard.html', profile=profile, week=week, records=records, appointments=appointments, notes=notes)


@app.route('/profile', methods=['GET', 'POST'])
@login_required()
def profile():
    conn = get_db()
    if request.method == 'POST':
        data = (session['user_id'], request.form.get('age'), request.form.get('weight'), request.form.get('due_date'),
                request.form.get('medical_history'), request.form.get('emergency_contact'))
        existing = conn.execute('SELECT id FROM pregnancy_profiles WHERE user_id=?', (session['user_id'],)).fetchone()
        if existing:
            conn.execute('''UPDATE pregnancy_profiles SET age=?, weight=?, due_date=?, medical_history=?, emergency_contact=? WHERE user_id=?''',
                         (data[1], data[2], data[3], data[4], data[5], session['user_id']))
        else:
            conn.execute('''INSERT INTO pregnancy_profiles(user_id, age, weight, due_date, medical_history, emergency_contact)
                            VALUES(?,?,?,?,?,?)''', data)
        conn.commit()
        flash('Pregnancy profile saved.', 'success')
        return redirect(url_for('dashboard'))
    profile = conn.execute('SELECT * FROM pregnancy_profiles WHERE user_id=?', (session['user_id'],)).fetchone()
    conn.close()
    return render_template('profile.html', profile=profile)


@app.route('/health', methods=['GET', 'POST'])
@login_required()
def health():
    if request.method == 'POST':
        record = {
            'bp_systolic': int(request.form.get('bp_systolic') or 0),
            'bp_diastolic': int(request.form.get('bp_diastolic') or 0),
            'blood_sugar': float(request.form.get('blood_sugar') or 0),
            'sleep_hours': float(request.form.get('sleep_hours') or 0),
            'water_intake': float(request.form.get('water_intake') or 0),
        }
        risk, recommendation = ai_assessment(record)
        conn = get_db()
        conn.execute('''INSERT INTO health_records(user_id, record_date, weight, bp_systolic, bp_diastolic, blood_sugar, water_intake, sleep_hours, notes, risk_level, ai_recommendation)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                     (session['user_id'], request.form.get('record_date'), request.form.get('weight'), record['bp_systolic'], record['bp_diastolic'], record['blood_sugar'], record['water_intake'], record['sleep_hours'], request.form.get('notes'), risk, recommendation))
        conn.commit()
        conn.close()
        flash('Health record added with AI assessment.', 'success')
        return redirect(url_for('dashboard'))
    return render_template('health.html')


@app.route('/appointments', methods=['GET', 'POST'])
@login_required()
def appointments():
    conn = get_db()
    if request.method == 'POST':
        conn.execute('INSERT INTO appointments(user_id, appointment_date, doctor_name, purpose) VALUES(?,?,?,?)',
                     (session['user_id'], request.form.get('appointment_date'), request.form.get('doctor_name'), request.form.get('purpose')))
        conn.commit()
        flash('Appointment reminder added.', 'success')
        return redirect(url_for('appointments'))
    rows = conn.execute('SELECT * FROM appointments WHERE user_id=? ORDER BY appointment_date ASC', (session['user_id'],)).fetchall()
    conn.close()
    return render_template('appointments.html', appointments=rows)


@app.route('/recommendations')
@login_required()
def recommendations():
    conn = get_db()
    profile = conn.execute('SELECT * FROM pregnancy_profiles WHERE user_id=?', (session['user_id'],)).fetchone()
    conn.close()
    week = pregnancy_week(profile['due_date']) if profile else None
    return render_template('recommendations.html', week=week)


@app.route('/chatbot', methods=['GET', 'POST'])
@login_required()
def chatbot():
    answer = None
    if request.method == 'POST':
        q = request.form.get('question', '').lower()
        if 'diet' in q or 'food' in q:
            answer = 'Eat balanced meals with fruits, vegetables, protein, whole grains, and iron-rich foods. Always follow your doctor’s diet plan.'
        elif 'exercise' in q:
            answer = 'Light walking, stretching, and doctor-approved prenatal exercises are generally helpful.'
        elif 'bp' in q or 'blood pressure' in q:
            answer = 'High BP can be risky in pregnancy. Track it regularly and consult your doctor for abnormal readings.'
        elif 'emergency' in q or 'pain' in q:
            answer = 'For severe pain, bleeding, dizziness, or emergency symptoms, contact a doctor immediately.'
        else:
            answer = 'Maintain regular checkups, hydration, rest, nutrition, and consult your doctor for personalized advice.'
    return render_template('chatbot.html', answer=answer)


@app.route('/doctor')
@login_required('doctor')
def doctor_dashboard():
    conn = get_db()
    patients = conn.execute("SELECT * FROM users WHERE role='user' ORDER BY name").fetchall()
    conn.close()
    return render_template('doctor_dashboard.html', patients=patients)


@app.route('/doctor/patient/<int:user_id>', methods=['GET', 'POST'])
@login_required('doctor')
def doctor_patient(user_id):
    conn = get_db()
    if request.method == 'POST':
        conn.execute('INSERT INTO doctor_notes(user_id, doctor_id, note) VALUES(?,?,?)',
                     (user_id, session['user_id'], request.form.get('note')))
        conn.commit()
        flash('Doctor note added.', 'success')
    patient = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
    profile = conn.execute('SELECT * FROM pregnancy_profiles WHERE user_id=?', (user_id,)).fetchone()
    records = conn.execute('SELECT * FROM health_records WHERE user_id=? ORDER BY record_date DESC', (user_id,)).fetchall()
    notes = conn.execute('SELECT * FROM doctor_notes WHERE user_id=? ORDER BY created_at DESC', (user_id,)).fetchall()
    conn.close()
    return render_template('doctor_patient.html', patient=patient, profile=profile, records=records, notes=notes)


@app.route('/admin')
@login_required('admin')
def admin_dashboard():
    conn = get_db()
    users = conn.execute('SELECT role, COUNT(*) AS count FROM users GROUP BY role').fetchall()
    all_users = conn.execute('SELECT id,name,email,role,created_at FROM users ORDER BY created_at DESC').fetchall()
    conn.close()
    return render_template('admin_dashboard.html', users=users, all_users=all_users)


@app.route('/report')
@login_required()
def report():
    conn = get_db()
    profile = conn.execute('SELECT * FROM pregnancy_profiles WHERE user_id=?', (session['user_id'],)).fetchone()
    records = conn.execute('SELECT * FROM health_records WHERE user_id=? ORDER BY record_date DESC', (session['user_id'],)).fetchall()
    conn.close()
    text = f"Pregnancy Health Report\nName: {session['name']}\nGenerated: {datetime.now()}\n\nProfile: {dict(profile) if profile else 'Not created'}\n\nHealth Records:\n"
    for r in records:
        text += f"{r['record_date']} | Risk: {r['risk_level']} | Recommendation: {r['ai_recommendation']}\n"
    path = os.path.join(APP_DIR, 'instance', 'pregnancy_report.txt')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return send_file(path, as_attachment=True, download_name='pregnancy_report.txt')


if __name__ == '__main__':
    init_db()
    app.run(debug=True)
