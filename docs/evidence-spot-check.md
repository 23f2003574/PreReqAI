# Evidence passage spot-check (2026-11-20, rows re-judged 2026-11-21 after the heading and paragraph changes moved them, again 2026-11-26 after the sentence-boundary change moved three, and 2026-12-16 after outline-based section titles changed every passage id and moved three, and 2026-12-17 after the author-grid reading order and the passage-search changes moved eight)

How the top evidence passages of ten concepts were judged on the three benchmark papers (`python -m backend.prereqai_eval --benchmark` papers; `backend/evidence.py`). A passage is
**useful** when it says what the concept is, does or is used for, and **not useful** when it is an incidental mention, a citation list or a table remark. The judgements are the
AI assistant's own reading of the quoted sentence, made once; a person should re-judge them. `tests/test_prereqai_evidence_quality.py` recomputes the passage ids, so this table
fails the test suite if the ranking changes and the table is not redone.

Result: **24 of 27 top passages useful (89%)**.

| paper | concept | rank | passage id | judgement | passage (start) |
|---|---|---|---|---|---|
| dpo | Direct Preference Optimization | 1 | `p-b620a09114` | useful | Our main contribution is Direct Preference Optimization (DPO), a simple RL-free algorithm  |
| dpo | Direct Preference Optimization | 2 | `p-990895f5f4` | useful | Our experiments show that DPO is at least as effective as existing methods, including PPO- |
| dpo | Direct Preference Optimization | 3 | `p-0a6dbd62b1` | useful | We propose Direct Preference Optimiza- tion (DPO), an algorithm that implicitly optimizes |
| dpo | Proximal Policy Optimization | 1 | `p-b094741518` | useful | We also consider PPO [39] using a reward function learned from the preference data and PPO |
| dpo | Proximal Policy Optimization | 2 | `p-2512695858` | useful | In our sentiment experiments, we use two implementations of PPO-GT, one of-the-shelf versi |
| dpo | Proximal Policy Optimization | 3 | `p-990895f5f4` | useful | Our experiments show that DPO is at least as effective as existing methods, including PPO- |
| dpo | Reward Model | 1 | `p-c89292c195` | useful | Reward Modelling Phase: In the second phase the SFT model is prompted with prompts x to pr |
| dpo | Reward Model | 2 | `p-f1c1eb3891` | useful | In this paper we introduce a new parameterization of the reward model in RLHF that enables |
| dpo | Reward Model | 3 | `p-44406f2a62` | not useful | The added constraint is important, as it prevents the model from deviating too far from th |
| dpo | Bradley-Terry Model | 1 | `p-d799ace554` | useful | Note the optimization objective Eq. 5 is equivalent to a Bradley-Terry model with a reward |
| dpo | Bradley-Terry Model | 2 | `p-9958f8e9b4` | useful | We consider the general Plackett-Luce (with the Bradley-Terry model a special case for K = |
| dpo | Bradley-Terry Model | 3 | `p-5054cdec32` | useful | Like existing algorithms, DPO relies on a theoretical preference model (such as the Bradle |
| mixtral | Mixture of Experts | 1 | `p-7355daf840` | useful | We introduce Mixtral 8x7B, a Sparse Mixture of Experts (SMoE) language model. |
| mixtral | Mixture of Experts | 2 | `p-ddfbb33a2e` | useful | During the MoE layer’s execution, tokens meant to be processed by a specific expert are ro |
| mixtral | Mixture of Experts | 3 | `p-1af698a280` | useful | In a Transformer model, the MoE layer is applied independently per token and replaces the  |
| mixtral | Expert Routing | 1 | `p-8d615c8d8f` | useful | For every token, at each layer, a router network selects two experts to process the curren |
| mixtral | Expert Routing | 2 | `p-ec1ea09acf` | useful | At every layer, for every token, a router network chooses two of these groups (the “expert |
| mixtral | Expert Routing | 3 | `p-eed26acc62` | useful | Here, G(x)i denotes the n-dimensional output of the gating network for the i-th expert, an |
| mixtral | Supervised Fine-Tuning | 1 | `p-55678f4694` | useful | We train Mixtral - Instruct using supervised fine-tuning (SFT) on an instruction dataset f |
| mixtral | Supervised Fine-Tuning | 2 | `p-0cfe165753` | useful | We also present Mixtral 8x7B - Instruct, a chat model fine-tuned to follow instructions us |
| chain-of-thought | Chain-of-Thought | 1 | `p-d6924358a3` | useful | A chain of thought is a series of intermediate natural language reasoning steps that lead  |
| chain-of-thought | Chain-of-Thought | 2 | `p-48272fd66e` | useful | Although chain of thought is particularly suitable for math word problems, the language-ba |
| chain-of-thought | Chain-of-Thought | 3 | `p-a40dfc7600` | useful | Therefore, we test an alternative configura- tion where the chain of thought prompt is onl |
| chain-of-thought | Large Language Model | 1 | `p-9a494d60a4` | not useful | Finetuned GPT-3 and prior best are from Cobbe et al. (2021). |
| chain-of-thought | Large Language Model | 2 | `p-3389429c38` | useful | In particular, we show how such reasoning abilities emerge naturally in sufficiently large |
| chain-of-thought | Large Language Model | 3 | `p-63ee18ace5` | useful | Chain-of-thought prompting enables large language models to solve challenging math problem |
| chain-of-thought | Reinforcement Learning | 1 | `p-bcc778cb24` | not useful | As examples, it has been shown that natural language intermediate steps can improve perfor |
