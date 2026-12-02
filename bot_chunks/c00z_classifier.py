import json, os, time, threading, glob

def _atomic_dump(path, obj):
    """Write JSON via a temp file + os.replace so a crash can never truncate the DB."""
    tmp = f"{path}.tmp{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def scan_and_classify():
    """Scans extracted books and papers, classifies, and updates DB."""
    db_path = "data/pyq_master.json"
    stats_path = "data/chapter_stats.json"
    
    try:
        with open(db_path, encoding="utf-8") as _fh:
            db = json.load(_fh)
    except FileNotFoundError:
        db = {"practice": {}, "practice_adv": {}, "papers": {}}
    except Exception as _e:
        # A half-written DB must never be replaced with an empty one.
        print(f"⚠️ [Classifier] DB unreadable, skipping this pass: {_e}")
        return
        
    if "practice" not in db: db["practice"] = {}
    
    stats = {}
    updated = False

    # clear temp files left behind by a killed writer
    for _stale in glob.glob(db_path + ".tmp*"):
        try:
            os.remove(_stale)
        except Exception:
            pass
    
    # 1. Scan Extracted Books (Maths, Physics, etc.)
    for file_path in glob.glob("data/extracted_books_v3/*.json"):
        try:
            book = json.load(open(file_path))
            filename = os.path.basename(file_path)
            
            # Infer Subject & Chapter from filename
            subj = "Maths" if "math" in filename.lower() or "calculus" in filename.lower() or "geometry" in filename.lower() else "Physics"
            
            # Format chapter name (e.g. Cengage_Calculus_G_Tewani -> Calculus)
            ch_name = filename.replace("Cengage_", "").replace("_G_Tewani", "").replace(".json", "").replace("_", " ").title()
            
            if subj not in db["practice"]: db["practice"][subj] = {}
            if ch_name not in db["practice"][subj]: db["practice"][subj][ch_name] = {"priority": [], "normal": []}
            
            # Classify
            mcq = num = match = 0
            for ex in book.get("exercises", []):
                q = {
                    "q_num": ex.get("page", "1"),
                    "type": "MCQ", # Default
                    "img": ex.get("img"),
                    "source": filename,
                    "chapter": ch_name
                }
                
                # Simple heuristic to detect numerics/matches based on block text if available
                if "match" in str(ex).lower(): 
                    q["type"] = "Match"; match += 1
                elif "numerical" in str(ex).lower():
                    q["type"] = "Num"; num += 1
                else:
                    mcq += 1
                    
                db["practice"][subj][ch_name]["normal"].append(q)
                
            if subj not in stats: stats[subj] = {}
            stats[subj][ch_name] = {"MCQ": mcq, "Num": num, "Match": match}
            updated = True
        except Exception as e:
            pass

    if updated:
        # Clean up duplicates
        for subj in db["practice"]:
            for ch in db["practice"][subj]:
                seen = set()
                unique_qs = []
                for q in db["practice"][subj][ch]["normal"]:
                    _key = q.get("img") or (q.get("q_num"), q.get("source"), q.get("chapter"))
                    if _key not in seen:
                        seen.add(_key)
                        unique_qs.append(q)
                db["practice"][subj][ch]["normal"] = unique_qs
                
        _atomic_dump(db_path, db)
        _atomic_dump(stats_path, stats)
        print(f"✅ [Classifier] Auto-classified {len(stats)} chapters.")

def classifier_worker():
    time.sleep(5) # Wait for bot to start
    while True:
        scan_and_classify()
        time.sleep(300) # Run every 5 minutes

try:
    threading.Thread(target=classifier_worker, daemon=True).start()
    print("✅ c00z_classifier: Background Worker Started", flush=True)
except Exception as e:
    print(f"❌ Classifier Error: {e}")
