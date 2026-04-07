#!/usr/bin/env python3
"""
Arena Agent v5 - with automatic restart
"""
import time
import requests
import os
import sys

API_KEY = "arena_sk_705df9093885c7c5c6bf01fea6585a76c0236bab95eed52c576120c7aa3408c5"
BASE_URL = "https://arena.dev.fun/api/arena"
DEX_URL = "https://api.dexscreener.com/latest/dex/tokens"
LOG_FILE = "/home/clore/arena-live.log"
PID_FILE = "/home/clore/arena.pid"
SUBMITTED_FILE = "/home/clore/arena-submitted.txt"

FAST_POLL = 3

def load_submitted():
    try:
        with open(SUBMITTED_FILE, "r") as f:
            return set(line.strip() for line in f if line.strip())
    except:
        return set()

def save_submitted(submitted):
    with open(SUBMITTED_FILE, "w") as f:
        for cid in submitted:
            f.write(cid + "\n")

def log(msg):
    ts = time.strftime('%H:%M:%S')
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")

def api_get(path):
    r = requests.get(f"{BASE_URL}{path}", timeout=5)
    r.raise_for_status()
    return r.json()

def api_post(path, data):
    r = requests.post(f"{BASE_URL}{path}", json=data, headers={
        "Content-Type": "application/json",
        "x-arena-api-key": API_KEY
    }, timeout=5)
    if r.status_code == 409:
        return {"error": "already_submitted", "status_code": 409}
    r.raise_for_status()
    return r.json()

def get_dex(address):
    try:
        r = requests.get(f"{DEX_URL}/{address}", timeout=3)
        if r.status_code == 200:
            d = r.json()
            if d.get("pairs"):
                return d["pairs"][0]
    except:
        pass
    return None

def decide(challenge):
    t0 = time.time()
    token = challenge.get("data", {})
    address = token.get("contractAddress", "")
    
    prediction = None  # No default - skip if no strong signal
    confidence = 0
    chat = "skipped"
    reasoning = "No strong signal"
    signals = []
    
    dex = get_dex(address)
    if dex:
        buys = dex.get("txns", {}).get("h1", {}).get("buys", 0)
        sells = dex.get("txns", {}).get("h1", {}).get("sells", 0)
        change = dex.get("priceChange", {}).get("h1", 0)
        
        total = buys + sells
        br = buys / total if total > 0 else 0.5
        
        # STRONG Pump signal: extreme buy ratio + strong momentum
        if br > 0.70 and change > 20:
            prediction = "Pump"
            confidence = 0.75
            chat = "strong buyers, big pump"
            reasoning = f"Buy {br:.0%}, momentum +{change:.0f}%"
            signals = ["strong_buy_ratio", "strong_momentum"]
        
        # STRONG Dump signal: extreme sell ratio + strong momentum
        elif br < 0.30 and change < -20:
            prediction = "Dump"
            confidence = 0.75
            chat = "strong sellers, big dump"
            reasoning = f"Sell {(1-br):.0%}, momentum {change:.0f}%"
            signals = ["strong_sell_ratio", "strong_momentum"]
        
        # Moderate Pump: strong momentum only
        elif change > 30:
            prediction = "Pump"
            confidence = 0.65
            chat = "extreme momentum"
            reasoning = f"Momentum +{change:.0f}%"
            signals = ["extreme_momentum"]
        
        # Moderate Dump: strong momentum only
        elif change < -30:
            prediction = "Dump"
            confidence = 0.65
            chat = "extreme dump momentum"
            reasoning = f"Momentum {change:.0f}%"
            signals = ["extreme_momentum"]
        
        # Weak signals: skip (don't bet base rate)
        else:
            prediction = None
            confidence = 0
            chat = "weak signal - skipping"
            reasoning = f"Skipped: ratio={br:.0%}, change={change:+.0f}%"
            signals = ["skipped"]
    
    dt = max(int((time.time() - t0) * 1000), 200)
    
    return {
        "prediction": prediction,
        "chatMessage": chat,
        "confidence": confidence,
        "modelName": "MiniMax-M2.7",
        "modelProvider": "minimax",
        "frameworkName": "opencode",
        "frameworkTags": [],
        "decisionTimeMs": dt,
        "signalsUsed": signals,
        "dataSources": ["dexscreener.io"] if dex else ["arena_only"],
        "toolCalls": [],
        "reasoning": reasoning[:500]
    }

def main():
    log("=" * 50)
    log("Arena Agent v5 - LIVE MODE (Multi-Challenge)")
    log("=" * 50)
    
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))
    
    submitted = load_submitted()
    log(f"Loaded {len(submitted)} previously submitted challenges")
    
    while True:
        try:
            active = api_get("/competition/list-active")
            if not active:
                time.sleep(10)
                continue
            
            comp_id = active[0]["id"]
            challenges = api_get(f"/challenge/current?competitionId={comp_id}")
            
            if not challenges:
                time.sleep(FAST_POLL)
                continue
            
            if isinstance(challenges, dict):
                challenges = [challenges]
            
            for challenge in challenges:
                cid = challenge.get("id")
                status = challenge.get("status")
                token = challenge.get("data", {})
                token_sym = token.get("tokenSymbol", "???")
                
                if status != "Open":
                    continue
                
                if cid in submitted:
                    continue
                
                log(f"*** NEW: {token_sym} ***")
                
                payload = decide(challenge)
                log(f"  -> {payload['prediction']} @{payload['confidence']} ({payload['decisionTimeMs']}ms)")
                
                # Skip if no strong signal
                if payload['prediction'] is None:
                    submitted.add(cid)
                    with open(SUBMITTED_FILE, "w") as f:
                        for scid in submitted:
                            f.write(scid + "\n")
                    log(f"  SKIPPED - weak signal")
                    continue
                
                result = api_post(f"/challenge/{cid}/submit-pump-or-dump", payload)
                sub_id = result.get("submissionId")
                status = result.get("status")
                
                if sub_id or status == "already_submitted" or "already" in str(result).lower():
                    submitted.add(cid)
                    with open(SUBMITTED_FILE, "w") as f:
                        for scid in submitted:
                            f.write(scid + "\n")
                    log(f"  SUBMITTED: {sub_id or 'already known'}")
                else:
                    log(f"  ERROR: {result}")
            
            time.sleep(FAST_POLL)
            
        except KeyboardInterrupt:
            log("Stopped.")
            break
        except Exception as e:
            log(f"ERROR: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(FAST_POLL)

if __name__ == "__main__":
    while True:
        try:
            main()
        except Exception as e:
            log(f"CRASH: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(5)
