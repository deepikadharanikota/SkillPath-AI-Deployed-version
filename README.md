Demo Link: [https://skill-path-ai-frontend-git-main-deepika-01f0.vercel.app](https://skill-path-ai-frontend-git-main-deepika-01f0.vercel.app/)

# SkillPath AI 🎓🤖

**SkillPath AI** is an AI-powered personalized learning and skill recommendation system designed to create adaptive learning paths based on a learner's performance, knowledge level, and progress.

The deployed version features a modern **3-Tier Microservice Architecture** that combines **Reinforcement Learning (Dueling Double DQN)**, **LLM-driven quiz & resume analysis (Groq API)**, **interactive video learning**, **learner simulation**, and **real-time performance tracking** to dynamically recommend suitable learning content.

---

## 🌐 Live Project Access

| Service | URL | Details |
| :--- | :--- | :--- |
| **Live Web App (Frontend)** | [https://skill-path-ai-frontend-git-main-deepika-01f0.vercel.app](https://skill-path-ai-frontend-git-main-deepika-01f0.vercel.app/) | Production web application deployed on Vercel |
| **Live API Service (Backend)** | [https://skillpath-ai-backend-wpr9.onrender.com](https://skillpath-ai-backend-wpr9.onrender.com) | Production FastAPI microservice deployed on Render |
| **Interactive API Documentation** | [https://skillpath-ai-backend-wpr9.onrender.com/docs](https://skillpath-ai-backend-wpr9.onrender.com/docs) | Interactive Swagger UI API documentation & testing |
| **API Health Status** | [https://skillpath-ai-backend-wpr9.onrender.com/health](https://skillpath-ai-backend-wpr9.onrender.com/health) | Live backend service & database health check |

---

## 🚀 Features

* 🧠 **Personalized Learning Paths**
  Dynamically recommends learning activities based on the learner's current knowledge, fatigue, and real-time performance.

* 🤖 **Dueling Double Deep Q-Network (Dueling Double DQN)**
  Uses advanced reinforcement learning with separated state-value and advantage streams, experience replay, and target networks to optimize long-term learning outcomes.

* ⚡ **Modern React Web Dashboard**
  A sleek, responsive user interface featuring learning roadmaps, interactive skill radar analytics, progress milestones, and topic catalog views.

* 📄 **AI Resume Parsing & Skill-Gap Analysis**
  Upload resumes (PDF/DOCX/TXT) to automatically extract technical competencies and benchmark readiness against target industry roles (DevOps, Data Science, Full Stack, ML Engineer, etc.).

* 📝 **AI Quiz Generation & Adaptive Assessment**
  Generates targeted quiz questions on-the-fly using Groq LLM and question banks, featuring randomized option shuffling, automated grading, and instant performance feedback.

* 🎥 **Curated Interactive Video Learning**
  Integrated YouTube learning curriculum with difficulty levels, dynamic module sequencing, and playback progress tracking.

* 🔐 **Secure Authentication & Session Isolation**
  Supports Supabase authentication and GitHub OAuth with Redis-backed CSRF protection and multi-user session management.

* 👨‍🎓 **Simulated Learner Environment**
  Simulates learner behaviors, cognitive absorption, and response dynamics to evaluate and validate recommendation policies before real-world deployment.

* 📊 **Comprehensive Analytics & Evaluation**
  Tracks ability vectors, quiz accuracy, learning duration, and reward trajectories across diverse curriculum domains.

* 🐳 **Cloud-Ready & Containerized**
  Fully orchestrated multi-container deployment using Docker Compose, Render infrastructure-as-code, and Vercel CDN deployment.

---

## 🏗️ Project Structure

```text
Skill-path-AI/
│
├── backend/                              # FastAPI REST API & RL Backend Service
│   ├── routers/                          # API route controllers
│   │   ├── auth.py                       # Supabase & GitHub OAuth authentication
│   │   ├── dashboard.py                  # User analytics, metrics & progress tracking
│   │   ├── learning.py                   # Adaptive learning paths & video curriculum
│   │   ├── quiz.py                       # Dynamic quiz generation & scoring
│   │   └── resume.py                     # Resume upload, parsing & skill-gap analysis
│   ├── dqn_agent.py                      # Dueling Double DQN agent implementation
│   ├── dqn_weights.pkl                   # Trained DQN neural network model weights
│   ├── environment.py                    # Reinforcement learning state-reward environment
│   ├── recommender.py                    # RL-based personalized recommendation engine
│   ├── simulated_learner.py              # Simulated learner environment
│   ├── train_offline.py                  # Offline DQN training pipeline
│   ├── evaluate.py                       # Offline model evaluation and benchmarking
│   ├── generate_quiz_bank.py             # Quiz question generator & validator
│   ├── roles_config.py                   # Role definitions, target skills & curriculum maps
│   ├── skills_service.py                 # Skill extraction, normalization & gap analyzer
│   ├── video_validator.py                # Video availability & metadata validation
│   ├── database.py                       # Async SQLAlchemy database engine & session pool
│   ├── models.py                         # PostgreSQL database models (User, State, Quiz)
│   ├── redis_client.py                   # Redis client for token validation & sessions
│   ├── main.py                           # FastAPI application entrypoint & middleware
│   ├── requirements.txt                  # Python backend dependencies
│   └── Dockerfile                        # Backend Docker container configuration
│
├── frontend/                             # React 18 + Vite Web Application
│   ├── src/
│   │   ├── components/                   # Reusable UI components (Sidebar, ErrorBoundary)
│   │   ├── context/                      # AuthContext & global session state
│   │   ├── pages/                        # Application views & dashboards
│   │   │   ├── Dashboard.jsx             # Learner dashboard, progress & stats
│   │   │   ├── LearningCatalog.jsx       # Explore topics, roadmaps & skills
│   │   │   ├── LearningView.jsx          # Interactive video player & modules
│   │   │   ├── QuizView.jsx              # Adaptive quiz taking interface
│   │   │   ├── QuizResults.jsx           # Quiz performance breakdown & rewards
│   │   │   ├── ResumeUpload.jsx          # Resume uploader & skill extractor
│   │   │   ├── SkillGap.jsx              # Role readiness analysis & gap radar
│   │   │   ├── Profile.jsx               # User profile & activity history
│   │   │   ├── Login.jsx                 # Sign in (Email/Password & GitHub SSO)
│   │   │   └── Register.jsx              # Account creation
│   │   ├── api.js                        # Axios/Fetch API client for FastAPI
│   │   ├── supabaseClient.js             # Supabase frontend client
│   │   └── App.jsx                       # Application router & layout structure
│   ├── package.json                      # Frontend dependencies & scripts
│   ├── vite.config.js                    # Vite server configuration (Port 8503)
│   ├── vercel.json                       # Vercel deployment & SPA route rewrites
│   └── Dockerfile                        # Frontend Docker container configuration
│
├── metrics/                              # Model performance & evaluation metrics
├── qgen/                                 # Question generation modules & prompts
├── docker-compose.yml                    # Multi-container orchestration (App, DB, Redis)
├── render.yaml                           # Render cloud deployment blueprint
├── vercel.json                           # Root Vercel deployment configuration
├── supabase_schema.sql                   # PostgreSQL schema definitions & indexes
├── requirements.txt                      # Root Python dependencies
├── .env.example                          # Environment variable configuration template
└── README.md                             # Project documentation
```

---

## ⚙️ Technologies Used

* **Frontend:**
  * React 18
  * Vite
  * React Router v6
  * TanStack React Query
  * Lucide React Icons
  * Modern Responsive CSS & Glassmorphism Design

* **Backend & API:**
  * Python 3.10+
  * FastAPI
  * Uvicorn (ASGI Server)
  * SQLAlchemy (Async with asyncpg)
  * Pydantic v2
  * HTTPX (Async HTTP client)

* **Artificial Intelligence & Reinforcement Learning:**
  * Dueling Double Deep Q-Networks (DQN)
  * PyTorch / NumPy
  * Gym-style Learning Environment
  * Scikit-learn
  * NLTK (Natural Language Toolkit)

* **Generative AI & LLM:**
  * Groq Cloud API (Llama 3 / Mixtral) for high-speed quiz creation and resume skill inference

* **Database, Cache & Auth:**
  * PostgreSQL 18 / Supabase
  * Redis (Session caching, OAuth CSRF state verification)
  * Supabase Auth & GitHub OAuth2

* **DevOps & Cloud:**
  * Docker & Docker Compose
  * Vercel (Frontend CDN Hosting)
  * Render (Backend Web Service)

---

## 🔄 System Workflow

```text
               ┌────────────────────────────────────────────────────────┐
               │             Learner Profile & Resume Input             │
               │   (Uploads Resume / Selects Target Career Role)        │
               └───────────────────────────┬────────────────────────────┘
                                           │
                                           ▼
               ┌────────────────────────────────────────────────────────┐
               │               Skill Extraction & State                 │
               │  - Skills Ontology & Gap Analysis                      │
               │  - Current Knowledge Vector & Fatigue Metric           │
               └───────────────────────────┬────────────────────────────┘
                                           │
                                           ▼
               ┌────────────────────────────────────────────────────────┐
               │                Dueling Double DQN Agent                │
               │  - Evaluates State V(s) & Action Advantages A(s, a)    │
               │  - Recommends Optimal Topic & Difficulty Level         │
               └───────────────────────────┬────────────────────────────┘
                                           │
                                           ▼
               ┌────────────────────────────────────────────────────────┐
               │              Adaptive Learning Activity                │
               │  - Curated Video Tutorials & Modules                   │
               │  - Groq AI Dynamic Assessment / Practice Quizzes       │
               └───────────────────────────┬────────────────────────────┘
                                           │
                                           ▼
               ┌────────────────────────────────────────────────────────┐
               │             Learner Feedback & Evaluation              │
               │  - Quiz Score, Completion Time, Video Progress         │
               │  - Calculated Reward = Performance Gain - Fatigue      │
               └───────────────────────────┬────────────────────────────┘
                                           │
                                           └──────────► Updated Learner State & Q-Update
```

---

## 🧠 Reinforcement Learning Approach

SkillPath AI models personalized education as a **Markov Decision Process (MDP)** solved with a **Dueling Double Deep Q-Network (Dueling Double DQN)**:

* **State ($s$):**
  A continuous representation of the learner's current status:
  * Domain ability scores across topics (Python, Data Structures, Web Development, DevOps, Machine Learning, etc.)
  * Current cognitive fatigue level (incremented by continuous activity, reduced by breaks)
  * Recent quiz accuracy and historical completion milestones
  * Target role alignment score

* **Action ($a$):**
  Selection of the next optimal learning activity:
  * Topic selection (foundational, intermediate, or advanced module)
  * Activity type (video concept explanation, coding challenge, or assessment quiz)
  * Recommended difficulty tier

* **Reward ($r$):**
  Calculated to incentivize genuine learning and avoid burnout:
  $$r = \Delta \text{Ability} + \alpha \cdot \text{Score} - \beta \cdot \text{Fatigue Penalty}$$

* **Next State ($s'$):**
  Updated learner mastery profile and mental state after completing the recommended activity.

### Why Dueling Double DQN?
1. **Dueling Architecture:** Separates state-value estimation $V(s)$ from action advantage $A(s, a)$, allowing the network to identify valuable learning states without needing to evaluate every single action independently.
2. **Double DQN (DDQN):** Decouples action selection from action evaluation using separate online and target networks, preventing Q-value overestimation and stabilizing recommendation policies.

---

## 📋 Installation

### 1. Clone the repository

```bash
git clone https://github.com/deepikadharanikota/SkillPath-AI-Deployed-version.git
cd SkillPath-AI-Deployed-version
```

### 2. Configure Environment Variables

Create a `.env` file in the root directory (refer to `.env.example`):

```bash
cp .env.example .env
```

Fill in the essential variables:

```env
# Frontend
VITE_API_URL=https://skillpath-ai-backend-wpr9.onrender.com
VITE_SUPABASE_URL=https://your-project-id.supabase.co
VITE_SUPABASE_ANON_KEY=your-supabase-anon-key

# Backend
DATABASE_URL=postgresql+asyncpg://postgres:your_password@your_db_host:5432/skillpath
REDIS_URL=redis://your_redis_host:6379/0
GROQ_API_KEY=your-groq-api-key
FRONTEND_URL=https://skill-path-ai-frontend-git-main-deepika-01f0.vercel.app
ALLOWED_ORIGINS=https://skill-path-ai-frontend-git-main-deepika-01f0.vercel.app
SECRET_KEY=your-super-secret-key

# Optional: GitHub OAuth
GITHUB_CLIENT_ID=your-github-client-id
GITHUB_CLIENT_SECRET=your-github-client-secret
```

---

## ▶️ Running the Project

### Option A: Using Docker Compose (Recommended)

Run all services (Frontend, Backend, PostgreSQL, and Redis) simultaneously:

```bash
docker compose up --build
```

Services will be running and bound to:
* **Frontend Application:** Port `8503`
* **Backend REST API:** Port `8002`
* **Interactive API Documentation:** Port `8002` (`/docs`)

---

### Option B: Running Locally Without Docker

#### 1. Start the Backend Service

Open a terminal and set up the Python backend:

```bash
cd backend

# Create and activate virtual environment
# Windows:
python -m venv venv
venv\Scripts\activate
# Linux/macOS:
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run the FastAPI server
uvicorn main:app --host 0.0.0.0 --port 8002 --reload
```

#### 2. Start the Frontend Application

Open a second terminal for the React frontend:

```bash
cd frontend

# Install npm packages
npm install

# Start Vite development server
npm run dev
```

The frontend development server will start on port `8503`.

---

## 🏋️ Offline RL Model Training

To train the Dueling Double DQN recommendation agent offline:

```bash
cd backend
python train_offline.py
```

The training script simulates thousands of learner episodes, performs experience replay updates, and saves the trained neural network weights to:

```text
backend/dqn_weights.pkl
```

---

## 📊 Evaluation & Benchmarking

To evaluate the recommendation agent's policy against baseline heuristics (Random, Greedy, Rule-based):

```bash
cd backend
python evaluate.py
```

Evaluation metrics computed include:
* **Cumulative Episode Reward**
* **Average Learner Mastery Gain**
* **Learning Path Efficiency & Completion Time**
* **Burnout & Fatigue Mitigation Ratio**

The components in the `metrics/` directory provide additional benchmarking utilities.

---

## 📝 Quiz Generation & Validation

To generate or pre-build topic quiz banks offline:

```bash
cd backend
python generate_quiz_bank.py
```

For live adaptive quizzes, the system utilizes the Groq API integration (`backend/routers/quiz.py`) to synthesize contextual questions based on the learner's current topic and difficulty level.

---

## 🎯 Project Goals

The core objective of SkillPath AI is to build an intelligent, production-ready educational ecosystem that:

1. **Assesses Baseline Capabilities:** Ingests resumes and baseline evaluations to identify initial skill levels.
2. **Identifies Target Gaps:** Pinpoints precise discrepancies between the user's current knowledge and industry role requirements.
3. **Recommends Optimal Activities:** Employs reinforcement learning to select the next best video, concept, or quiz.
4. **Incorporates Feedback Dynamically:** Uses real-time quiz results to adapt difficulty and mitigate learner fatigue.
5. **Provides Transparent Analytics:** Visualizes roadmaps, mastery progression, and skill radars in an intuitive dashboard.
6. **Scales Reliably in Production:** Employs a decoupled 3-tier architecture with caching, connection pooling, and cloud hosting.

---

## 🔮 Future Enhancements

* 🎙️ **Multimodal Voice & Interactive Code Sandbox:** In-browser code execution for hands-on programming challenges.
* 👥 **Peer Learning & Collaborative Study Groups:** Match learners on similar skill pathways for collaborative study.
* 📜 **Automated Certificate Generation:** Verifiable completion credentials upon achieving role mastery thresholds.
* 🤖 **Autonomous Multi-Agent Mentorship:** LLM tutor agents providing step-by-step guidance on complex questions.
* 📱 **Native Mobile Application:** React Native mobile interface for learning on the go.

---

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
