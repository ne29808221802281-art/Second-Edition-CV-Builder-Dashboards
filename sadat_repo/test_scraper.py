from linkedin_jobs_scraper import *

# --- HTML parsing against LinkedIn guest-API-shaped markup ---
search_html = """
<li><div class="base-card job-search-card" data-entity-urn="urn:li:jobPosting:3912345678">
<a class="base-card__full-link" href="https://eg.linkedin.com/jobs/view/data-engineer-at-acme-3912345678?trk=x"></a>
<h3 class="base-search-card__title"> Senior Data Engineer </h3>
<h4 class="base-search-card__subtitle"><a>Acme Tech</a></h4>
<span class="job-search-card__location">Cairo, Cairo, Egypt</span>
<time datetime="2026-10-05">1 week ago</time></div></li>"""
cards = parse_search_cards(search_html)
print(cards)
assert cards[0]["job_id"] == "3912345678" and cards[0]["company"] == "Acme Tech"

detail_html = """
<div class="show-more-less-html__markup"><p>Hybrid role in Cairo.</p>
<ul><li>3-5 years of experience in data engineering</li>
<li>Strong SQL, Python, PySpark, Airflow; NumPy and Pandas</li>
<li>Azure Data Factory, Cloud Architecture, RAG pipelines, Prompt Engineering</li>
<li>Knowledge of R and C# or .NET is a plus. Machine Learning basics.</li></ul></div>
<ul><li class="description__job-criteria-item"><h3>Seniority level</h3><span>Mid-Senior level</span></li></ul>"""
d = parse_detail(detail_html)
rec = build_record(cards[0], d, None)
for k, v in rec.items():
    print(f"{k:24} {v}")
assert rec["work_mode"] == "Hybrid"
assert (rec["years_exp_min"], rec["years_exp_max"]) == (3, 5)
assert rec["level"] == "Senior" and rec["specialization"] == "Data Engineer"
for s in ["SQL", "Python", "R", "C#", ".NET", "NumPy", "Pandas", "Azure", "RAG", "Prompt Engineering", "Cloud Architecture"]:
    assert s in rec["technical_requirements"], s

# --- edge cases ---
assert classify_level("Software Engineering Intern", "", None) == "Intern"
assert classify_level("Junior QA Engineer", "", None) == "Junior"
assert classify_specialization("Network Test Engineer") in ("Network Engineer / Tester",)
assert classify_specialization("SOC Analyst") == "Cybersecurity"
assert classify_specialization("Machine Learning Engineer") == "AI / ML Engineer"
assert extract_years("Minimum of 2 years experience in Java") == (2, None)
assert extract_years("Fresh graduates welcome") == (0, 0)
assert "R" not in extract_skills("Plan R for the office team")
assert country_from_location("Giza, Giza, Egypt") == "Egypt"
print("\nALL TESTS PASSED")

# --- new skills and certificates ---
t = ("Looking for AZ-900 or AWS Certified Cloud Practitioner holders; CompTIA Security+ and CCNA are a plus. "
     "Experience with IoT, MQTT, Arduino, ROS robotics, UX/Figma, UML, data structures and algorithms, "
     "speech recognition, business analysis, OOP, excellent communication skills.")
sk = extract_skills(t)
for want in ["IoT", "Embedded/Hardware", "Robotics", "HCI/UX", "Software Design (UML/SDLC)",
             "Data Structures & Algorithms", "Speech Processing", "Business Analysis",
             "Programming Fundamentals", "Communication"]:
    assert want in sk, (want, sk)
ct = extract_certs(t)
for want in ["Microsoft AZ-900 Azure Fundamentals", "AWS Certified Cloud Practitioner", "CompTIA Security+", "Cisco CCNA"]:
    assert want in ct, (want, ct)
assert extract_certs("We use Azure and AWS daily; strong Python.") == []
assert extract_certs("Plan for the cka and ckad exams") != [] and extract_certs("Fluent in Arabic and English") == []
assert rec["certifications_mentioned"] == "" and "certifications_mentioned" in rec
print("NEW SKILLS + CERT TESTS PASSED")
