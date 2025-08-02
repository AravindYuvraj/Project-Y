# backend/main.py

import uvicorn
import os
import json
import google.generativeai as genai
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

# --- Configuration ---
load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    raise ValueError("GOOGLE_API_KEY environment variable not set.")
genai.configure(api_key=GOOGLE_API_KEY)

# --- Content Engine: Load the course ---
try:
    with open("course_quadratics.json", "r") as f:
        course_content = json.load(f)
    print(f"Course content '{course_content['course_title']}' loaded successfully.")
except FileNotFoundError:
    raise RuntimeError("FATAL ERROR: course_quadratics.json not found. Please ensure the file is in the same directory as main.py.")
except json.JSONDecodeError:
    raise RuntimeError("FATAL ERROR: course_quadratics.json is not a valid JSON file. Please check for syntax errors.")


# --- State Management ---
user_states = {}

# --- FastAPI App Setup ---
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_module_data(module_id: int) -> dict:
    """Retrieves all data for a given module ID."""
    for module in course_content["modules"]:
        if module["module_id"] == module_id:
            return module
    return {}

async def send_message(websocket: WebSocket, message_type: str, data: dict):
    """Helper function to send structured JSON messages to the frontend."""
    await websocket.send_json({"type": message_type, "payload": data})

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print(f"New connection: {websocket.client}")

    # Initialize state for the new user, starting at Module 1
    model = genai.GenerativeModel('gemini-1.5-flash')
    user_states[websocket] = {
        "current_module": 1,
        "chat_session": model.start_chat(history=[])
    }
    
    # --- ADDED THIS DEBUGGING CHECK ---
    # Send the initial module setup command to the frontend
    module_1_data = get_module_data(1)
    if not module_1_data:
        # This error will now appear in your server terminal if the module isn't found
        print("ERROR: Could not find data for Module 1 in the JSON file.")
        await send_message(websocket, "ERROR", {"message": "Server configuration error: Could not load course module 1."})
        return # Stop execution for this broken connection

    await send_message(websocket, "SET_MODULE", {
        "module_id": 1,
        "title": module_1_data.get("title"),
        "interactive": module_1_data.get("interactive"),
        "welcome_message": module_1_data.get("system_prompt")
    })
    
    try:
        while True:
            data_str = await websocket.receive_text()
            data = json.loads(data_str)
            
            state = user_states.get(websocket)
            if not state: continue

            module_data = get_module_data(state["current_module"])
            system_prompt = module_data.get("system_prompt")

            prompt = f"{system_prompt}\n\nHere is the student's latest action:\n{json.dumps(data)}"
            
            response = state["chat_session"].send_message(prompt)
            await send_message(websocket, "AI_RESPONSE", {"text": response.text})

    except WebSocketDisconnect:
        print(f"Connection closed: {websocket.client}")
        if websocket in user_states:
            del user_states[websocket]

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
