# backend/main.py

import uvicorn
import os
import json
import google.generativeai as genai
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

# --- Configuration & Content Engine ---
load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY: raise ValueError("GOOGLE_API_KEY not set.")
genai.configure(api_key=GOOGLE_API_KEY)

try:
    with open("course_quadratics.json", "r") as f:
        course_content = json.load(f)
    print(f"Course '{course_content['course_title']}' loaded.")
except FileNotFoundError:
    raise RuntimeError("FATAL: course_quadratics.json not found.")

# --- State Management & App Setup ---
user_states = {}
app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

def get_module_data(module_id: int) -> dict:
    for module in course_content["modules"]:
        if module["module_id"] == module_id:
            return module
    return {}

async def send_message(websocket: WebSocket, message_type: str, data: dict):
    await websocket.send_json({"type": message_type, "payload": data})

async def advance_module(websocket: WebSocket, state: dict, transition_data: dict = None):
    current_module_id = state["current_module"]
    if current_module_id < len(course_content["modules"]):
        next_module_id = current_module_id + 1
        state["current_module"] = next_module_id
        state["module_1_hits"] = 0
        state["miss_count"] = 0
        state["adjusted_sliders"] = set()
        
        next_module_data = get_module_data(next_module_id)
        
        await send_message(websocket, "SET_MODULE", {
            "module_id": next_module_id, "title": next_module_data.get("title"),
            "interactive": next_module_data.get("interactive"),
            "welcome_message": "You nailed all three! Incredible. You just used math — without any equations. Let me show you what you were really doing…",
            "transition_data": transition_data
        })
        print(f"Advanced user {websocket.client} to Module {next_module_id}")

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print(f"New connection: {websocket.client}")

    model = genai.GenerativeModel('gemini-1.5-flash')
    user_states[websocket] = {
        "current_module": 1, "module_1_hits": 0, "miss_count": 0,
        "adjusted_sliders": set(), "explained_sliders": set(),
        "chat_session": model.start_chat(history=[])
    }
    
    module_1_data = get_module_data(1)
    await send_message(websocket, "SET_MODULE", {
        "module_id": 1, "title": module_1_data.get("title"),
        "interactive": module_1_data.get("interactive"),
        "welcome_message": "Welcome, Commander! Your mission: hit all three targets using the cannon.\n\nYou have three mysterious controls — A, B, and C.\n\nForget the math for now. Just feel it. When you’re ready, fire!"
    })
    
    try:
        while True:
            data_str = await websocket.receive_text()
            data = json.loads(data_str)
            
            state = user_states.get(websocket)
            if not state: continue

            event_type = data.get("event")
            details = data.get("details", {})
            module_id = state["current_module"]
            module_data = get_module_data(module_id)
            system_prompt = module_data.get("system_prompt")

            if module_id == 1:
                if event_type == "target_hit":
                    state["module_1_hits"] += 1
                    state["miss_count"] = 0 # Reset miss count on a hit
                    hits = state["module_1_hits"]
                    if hits >= 3:
                        await advance_module(websocket, state, details)
                    else:
                        messages = {
                            1: "Boom! Target one down! You’ve got the eye. Two to go.",
                            2: "Another one! That’s two. You’re adjusting like a pro. What’s left?"
                        }
                        await send_message(websocket, "AI_RESPONSE", {"text": messages[hits]})
                
                elif event_type == "target_miss":
                    state["miss_count"] += 1
                    prompt = ""
                    if state["miss_count"] >= 4:
                        prompt = f"{system_prompt}\n\nThe student seems stuck (missed {state['miss_count']} times). Give them a kind pep talk and an open-ended tip, like suggesting they hold one slider steady while changing another."
                        state["miss_count"] = 0 # Reset after a big hint
                    else:
                        prompt = f"{system_prompt}\n\nThe student just missed a shot. Their last settings were {details}. Give them a short, playful coaching hint to help them adjust."
                    
                    response = state["chat_session"].send_message(prompt)
                    await send_message(websocket, "AI_RESPONSE", {"text": response.text})

            elif module_id == 2:
                if event_type == "slider_change":
                    coefficient = details.get("coefficient")
                    state["adjusted_sliders"].add(coefficient)
                    if coefficient not in state["explained_sliders"]:
                        state["explained_sliders"].add(coefficient)
                        prompt = f"{system_prompt}\n\nThe student just moved the '{coefficient}' slider for the first time. Provide a short, insightful explanation for what it does, then encourage them to keep exploring."
                        response = state["chat_session"].send_message(prompt)
                        await send_message(websocket, "AI_RESPONSE", {"text": response.text})

                    required_sliders = set(module_data.get("completion_trigger", {}).get("required_sliders", []))
                    if state["adjusted_sliders"].issuperset(required_sliders):
                        await advance_module(websocket, state)
            
    except WebSocketDisconnect:
        print(f"Connection closed: {websocket.client}")
        if websocket in user_states: del user_states[websocket]

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
