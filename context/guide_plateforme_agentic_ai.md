# Agentic AI : Concevoir, Assembler, Tester, Automatiser
**Guide détaillé de la plateforme Agentic AI**

Comprendre l'interface, les composants, les bundles et les nœuds de la plateforme. Un guide complet pour explorer les projets, les flows, le canvas, les composants natifs et les intégrations externes.

## Ce que couvre ce guide
1. **Vue générale :** Présentation de la plateforme et de ses usages.
2. **Création projet/flow :** Comment créer et organiser vos projets et flows.
3. **Canvas & logique visuelle :** Interface, nœuds et enchaînements.
4. **Familles de composants :** Détail des composants natifs par catégorie.
5. **Nœuds et services externes :** Utilisation des bundles et intégrations.

---

## 1. Vue d'ensemble de la plateforme
La plateforme vous permet de créer des projets, d'organiser vos flows et d'assembler des workflows visuellement, en vous appuyant sur une bibliothèque complète de composants.

*   **Overview :** Vue globale de vos projets, flows et ressources accessibles.
*   **Projects :** Permet de créer, organiser et gérer vos projets.
*   **Flows :** Gestion des flows dans un projet (création, organisation, accès).
*   **Canvas :** Espace visuel pour assembler et configurer vos workflows.
*   **Bibliothèque :** Composants natifs et bundles pour construire vos flows rapidement.

### Structure générale : Projet → Flow → Canvas
*   **Projet :** Conteneur qui regroupe vos flows, ressources et paramètres. Un espace de travail pour regrouper et organiser vos flows.
*   **Flow :** Processus métier ou fonctionnalité spécifique. Organise une logique complète autour d'un objectif précis.
*   **Canvas :** Espace visuel pour concevoir et assembler vos nœuds. Interface de conception où vous définissez la logique du flow.

---

## 2. Démarrage et Création
### Créer un projet
Un projet sert à regrouper vos flows et à structurer votre espace de travail.
1.  **Accéder à la zone Projets :** Depuis la page d'accueil.
2.  **Cliquer sur "Create Project" :** Pour ouvrir la fenêtre de création.
3.  **Saisir un nom de projet :** Clair et explicite.
4.  **Ajouter une description (optionnel) :** Pour préciser l'objectif du projet.
5.  **Confirmer la création :** Cliquez sur "Create".

**Bonnes pratiques :** Utilisez un nom clair (ex: Support Client), indiquez le contexte métier, ajoutez une description courte, et adoptez une organisation cohérente.

### Créer un flow
Un flow représente un seul workflow visuel dans un projet.
1.  **Entrer dans un projet :** Ouvrez le projet ciblé.
2.  **Cliquer sur "Create Flow" :** Depuis la page du projet.
3.  **Renseigner le nom du flow :** Clair et explicite.
4.  **Ajouter une description (optionnel).**
5.  **Valider :** Cliquez sur "Create".

**Cas d'usage d'un flow :** Support client (FAQ, RAG), Veille documentaire, Prototypage rapide, Assistants métiers (RH, Finance, IT), Automatisations.

### L'Architecture du Canvas
Le canvas est l'espace principal où l'on assemble et relie les nœuds du workflow.
1.  **Barre supérieure :** Actions principales (tester, enregistrer).
2.  **Zone de canvas :** Espace de travail.
3.  **Barre d'actions inférieure :** Zoom, ajustement de l'affichage.
4.  **Titre du flow :** Nom du workflow.
5.  **Bibliothèque de gauche :** Composants natifs classés par catégorie.
6.  **Bibliothèque de droite :** Bundles et intégrations externes.
7.  **Actions sur le canvas :** Ajouter (+), Relier, Configurer.

---

## 3. Vue globale des Familles de Composants (Briques Natives)

La bibliothèque est organisée en 8 familles natives :

1.  **Input & Output :** Échanger des données avec l'utilisateur ou l'extérieur (Chat Input, Chat Output, Text Input, Text Output, Webhook).
2.  **Data Sources :** Connecter et interroger des sources de données (API Request, Fusion Knowledge, FusionDB, Mock Data, SQL Database).
3.  **Models & Agents :** Accès aux modèles, prompts et mémoire (Language Model, Prompt Template, Agent, Embedding Model, MCP Tools, Message History).
4.  **LLM Operations :** Routage, transformation et structuration (Batch Run, LLM Selector, Smart Router, Smart Transform, Structured Output).
5.  **Files :** Lire, écrire et manipuler des fichiers (Directory, Fusion Knowledge, Read File, Write File).
6.  **Processing :** Transformation, parsing et manipulation (Data Operations, DataFrame Operations, DataFrame to Toolset, Dynamic Create Data, Parser, Split Text, Type Convert).
7.  **Flow Control :** Conditions, boucles et orchestration (If-Else, Listen, Loop, Notify, Run Flow).
8.  **Utilities :** Outils pratiques courants (Calculator, Current Date, Python Interpreter).

---

## 4. Vue globale des Bundles (Intégrations Externes)
Les bundles regroupent des composants prêts à l'emploi permettant d'intégrer des services externes dans vos flows.

### Catégories Principales :
*   **Fournisseurs LLM :** OpenAI, Anthropic, Groq, MistralAI, DeepSeek, xAI, OpenRouter, Ollama, Hugging Face, etc.
*   **Cloud & IA :** AWS, Azure, Google Cloud (Vertex AI), IBM, Cloudflare.
*   **Recherche & Web :** Tavily, SerpApi, Exa, YouTube, SearchApi, Wikipedia, DuckDuckGo.
*   **Vector Stores & RAG :** Pinecone, Chroma, FAISS, Qdrant, Weaviate, Milvus, Redis, pgvector.
*   **Bases de données & Stockage :** Cassandra, Couchbase, MongoDB, Supabase, ClickHouse, Elastic.
*   **Outils & Productivité :** Notion, Gmail, Google Workspace, GitHub, Slack, Discord, Jira.
*   **Intégrations larges :** Composio (Accès à des centaines d'applications SaaS et Web).
*   **Audio, Vidéo & Multimodal :** AssemblyAI, TwelveLabs, VLM Run, JigsawStack.
*   **Orchestration & Évaluation :** LangChain, LangWatch, Not Diamond, Cleanlab, CUGA.

### Détails de quelques Bundles clés :
*   **AI/ML API :** Génération de texte et embeddings via des nœuds génériques.
*   **Crawling & Scraping (Firecrawl, AgentQL, Apify) :** Transformer des sites web et documents (PDF) en données structurées.
*   **Composio :** Écosystème pour connecter vos agents à des outils de communication (Slack, Discord), productivité (Notion, Google Docs), développement (GitHub, Jira), et données (Airtable, Snowflake).
*   **Local & Runtime (LM Studio, Ollama, vLLM) :** Faire tourner des modèles open-source localement pour plus de confidentialité et de contrôle des coûts.
*   **Knowledge & Sources spécialisées :** arXiv (publications scientifiques), Glean (connaissance d'entreprise), WolframAlpha (calculs/mathématiques), Yahoo Finance.

---

## 5. Assembler un Flow Complet

La plateforme combine les composants principaux (8 familles) et les bundles pour construire des workflows complets :

1.  **Entrée & Sortie :** Recevoir la requête (ex: Chat Input).
2.  **Sources de données :** Interroger des API, bases ou le web.
3.  **Modèles & Agents :** Sélectionner le LLM ou l'agent adapté.
4.  **Opérations LLM :** Générer, classifier, extraire ou reformater.
5.  **Fichiers :** Lire, écrire, analyser ou enrichir.
6.  **Traitement :** Transformer et enrichir les données.
7.  **Contrôle de flux :** Appliquer des conditions, boucles.
8.  **Retourner le résultat :** Fournir la réponse (ex: Chat Output).

### Checklist de conception :
*   **Objectif :** Cas d'usage, résultat attendu, public cible ?
*   **Données :** Quelles sources, quels formats ?
*   **Modèle :** Quel LLM/Agent, modèle spécialisé, paramètres ?
*   **Outils :** Quels bundles et connecteurs ?
*   **Validation :** Comment tester, critères de qualité ?
*   **Sortie :** Quel format de résultat, où l'envoyer ?

---

## 6. Synthèse Finale & Bonnes Pratiques

**Méthode conseillée pour débuter :**
1.  **Explorer :** Découvrez l'interface et la bibliothèque.
2.  **Choisir un cas d'usage :** Identifiez un besoin concret et simple.
3.  **Créer un flow simple :** Assemblez quelques composants.
4.  **Connecter les données :** Reliez vos outils métiers.
5.  **Tester / Évaluer :** Utilisez le playground pour valider rapidement.
6.  **Industrialiser :** Optimisez et déployez en production.

**Messages clés :**
*   **Penser workflow :** La valeur vient de l'orchestration.
*   **Choisir les bons connecteurs :** Adaptez les bundles à vos besoins techniques.
*   **Tester tôt :** Expérimentez et itérez.
*   **Documenter :** Gardez des flows clairs (noms, descriptions).
*   **Itérer et améliorer :** Enrichissez progressivement vos flows.