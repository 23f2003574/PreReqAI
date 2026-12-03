"""Misconceptions of the practice concepts: what a learner who picks a particular wrong answer probably believes, and the one sentence that corrects it.

Every record has a stable `id` (concept slug and number), the `concept`, the misconception `text` (worded as a plausible answer, so the diagnostic offers it as a distractor), a `remediation` sentence, its `provenance` and `reviewed`.
ALL of them were written by an AI assistant on 2026-12-03 and NO person has reviewed them (`reviewed` is false for each): a flagged confusion is a hypothesis about the learner, never a diagnosis. The four concepts of the
older registry (`misconception_registry.py`) keep their wording and gain ids. A learner who picks a misconception's text has the record's id stored on the attempt (`misconception`), and the same one twice reaches the adaptive plan."""
import re

PROVENANCE = "written by an AI assistant, not human-reviewed"

_SOURCE = {
    "Attention": [("Attention stores long-term memory.", "Attention weighs the inputs of one forward pass; it keeps nothing between passes."),
                  ("Attention replaces every neural network layer.", "Attention is one layer type; Transformers still use feed-forward layers, normalisation and residual connections."),
                  ("Attention is the same as self-attention.", "Self-attention is the case where queries, keys and values come from one sequence; attention in general also covers cross-attention.")],
    "Transformer": [("Transformers do not use sequential information.", "Order enters through positional information added to the embeddings."),
                    ("Transformers completely eliminate positional information.", "Without positional encodings a Transformer cannot tell a sequence from a shuffled one.")],
    "Softmax": [("Softmax always chooses the correct class.", "Softmax turns scores into probabilities; the largest may still be wrong."),
                ("Softmax is a loss function.", "Softmax is an output normalisation; cross-entropy is the loss that uses it.")],
    "Graph Neural Network": [("Every graph requires a Graph Neural Network.", "Simple graph problems are often solved without learning; a GNN is for learning on graph structure."),
                             ("GNNs ignore edge information.", "Edges decide which nodes exchange messages, and edge features can be used too.")],
    "Backpropagation": [("Backpropagation is an optimiser that updates the weights.", "Backpropagation only computes gradients; an optimiser such as gradient descent uses them to update weights."),
                        ("Backpropagation runs the data backwards through the network.", "It sends the error gradient backwards using the chain rule; the data itself goes forward.")],
    "Cross-Entropy Loss": [("Cross-entropy loss measures the accuracy of the predictions.", "It measures how much probability the model gave the true class, which changes even when accuracy does not."),
                           ("Cross-entropy loss is the same as the squared error.", "Cross-entropy compares probability distributions; squared error compares numbers and penalises differently.")],
    "Overfitting": [("Overfitting means the model is too simple.", "Overfitting is a model that is too flexible for its data: it fits noise and does worse on new data."),
                    ("Overfitting is shown by a high training error.", "It shows as a low training error with a high error on held-out data.")],
    "Reinforcement Learning": [("Reinforcement learning needs labelled examples of the correct action.", "The agent learns from rewards for what it did, not from being told the correct action."),
                               ("Reinforcement learning maximises the immediate reward at each step.", "It maximises the expected return over time, so a small reward now can be given up for more later.")],
    "Diffusion Model": [("A diffusion model generates an image in a single forward pass of the noise.", "It denoises step by step over many steps, starting from pure noise."),
                        ("A diffusion model learns to add noise to images.", "The noising is a fixed process; the network learns to remove it.")],
    "Variational Autoencoder": [("A variational autoencoder encodes each input to a single fixed code.", "It encodes an input to a distribution, from which a code is sampled."),
                                ("A variational autoencoder is trained only to reconstruct its input.", "Its loss also has a KL term that keeps the latent distribution close to the prior.")],
    "Gradient Descent": [("Gradient descent always finds the global minimum.", "It finds a point where the gradient is small; on non-convex losses that can be a local minimum or saddle."),
                         ("Gradient descent moves in the direction of the gradient.", "It moves against the gradient, because the gradient points to where the loss increases fastest.")],
    "Adam Optimizer": [("Adam uses the same learning rate for every parameter.", "Adam scales each parameter's step by running estimates of its gradient moments."),
                       ("Adam does not need a learning rate.", "Adam still has a base learning rate; it adapts the step size per parameter around it.")],
    "Dropout": [("Dropout is applied at test time to make predictions more robust.", "Dropout is switched off at test time; its scaling makes the activations match."),
                ("Dropout removes neurons permanently.", "A different random set is dropped at each training step; none is removed from the final network.")],
    "Self-Attention": [("Self-attention compares each token only with the previous token.", "Each token attends to all tokens of the sequence, or to all earlier ones when masked."),
                       ("Self-attention has cost linear in the sequence length.", "Standard self-attention compares every pair of tokens, so its cost grows with the square of the length.")],
    "Multi-Head Attention": [("Multi-head attention repeats the same attention to average out noise.", "Each head has its own projections and can attend to different relations."),
                             ("Each attention head sees a different part of the input sequence.", "Each head sees the whole sequence, through its own learned projections.")],
    "Positional Encoding": [("Positional encodings are learned from the order of the training data.", "They are fixed functions of position, or learned per position; they do not come from the order of examples."),
                            ("Positional encodings are unnecessary because attention is order-aware.", "Attention alone is permutation-invariant; positions must be added.")],
    "Layer Normalization": [("Layer normalisation normalises across the examples of a batch.", "It normalises across the features of one example; batch normalisation uses the batch."),
                            ("Layer normalisation has no learned parameters.", "It has a learned scale and shift for each feature.")],
    "Residual Connection": [("A residual connection multiplies the layer output by the input.", "It adds the input to the layer's output."),
                            ("Residual connections make a network shallower.", "They let gradients flow through deep networks; the depth stays the same.")],
    "LoRA": [("LoRA updates all the weights of the model.", "LoRA freezes the pretrained weights and trains small low-rank matrices added to them."),
             ("LoRA makes the model smaller at inference without any other step.", "The low-rank update can be merged into the weights, but the model keeps its size.")],
    "Proximal Policy Optimization": [("PPO has no limit on how far one update can move the policy.", "PPO clips the probability ratio to keep an update close to the old policy."),
                                     ("PPO learns from a fixed dataset it never samples again.", "PPO collects new rollouts with the current policy and reuses them for a few epochs.")],
    "Tokenization": [("Tokenisation always splits text into whole words.", "Tokens can be words, subwords or characters; most language models use subwords."),
                     ("A model sees the raw characters of the text.", "A model sees token ids from its tokeniser, which can split words in unexpected places.")],
    "Convolutional Neural Network": [("A convolutional layer has separate weights for every position of the image.", "The same filter weights are shared across all positions."),
                                     ("Convolutional networks can only be used for images.", "Convolutions also work on sequences, audio and graphs' grid-like data.")],
    "Batch Normalization": [("Batch normalisation behaves identically in training and in inference.", "Training uses batch statistics; inference uses running averages."),
                            ("Batch normalisation normalises each example independently.", "It normalises with statistics over the batch; layer normalisation is the per-example one.")],
    "Maximum Likelihood Estimation": [("Maximum likelihood chooses the most probable parameters before seeing data.", "It chooses the parameters that make the observed data most probable; no prior is used."),
                                      ("Maximum likelihood estimation minimises the squared error.", "It maximises the likelihood; for Gaussian noise that reduces to squared error, but not in general.")],
    "Fine-Tuning": [("Fine-tuning trains a new model from random weights.", "Fine-tuning starts from pretrained weights and continues training."),
                    ("Fine-tuning cannot make a model forget earlier abilities.", "Fine-tuning can cause catastrophic forgetting of what the pretrained model did well.")],
    "Embedding": [("An embedding is a one-hot vector of the token.", "An embedding is a learned dense vector; one-hot vectors are sparse and unlearned."),
                  ("Embeddings of similar words are random until the end of training.", "Similar items get nearby embeddings because training makes them useful for the same predictions.")],
    "Markov Decision Process": [("In an MDP the next state depends on the whole history.", "The Markov property says the next state depends only on the current state and action."),
                                ("An MDP has no actions, only states.", "An MDP has states, actions, transitions and rewards.")],
    "Bellman Equation": [("The Bellman equation gives the reward of a single step.", "It relates a state's value to the immediate reward plus the discounted value of the next state."),
                         ("The Bellman equation is solved by gradient descent only.", "It can be solved by dynamic programming or approximated by sampling; gradient descent is one tool among them.")],
    "Policy Gradient": [("Policy gradient methods learn a value table for every state.", "They adjust the policy's parameters directly along an estimate of the expected return's gradient."),
                        ("Policy gradient estimates are low variance.", "They are high variance, which is why baselines and advantage estimates are used.")],
    "Q-Learning": [("Q-learning needs a model of the environment's transitions.", "Q-learning is model-free: it learns from sampled transitions."),
                   ("Q-learning follows the current policy when it updates.", "It is off-policy: it updates towards the best next action, whatever was taken.")],
    "Generative Adversarial Network": [("In a GAN the discriminator generates the images.", "The generator creates samples; the discriminator only judges real from generated."),
                                       ("GAN training minimises a single fixed loss.", "The two networks play a game with opposing objectives, which makes training unstable.")],
    "Monte Carlo Method": [("Monte Carlo methods give the exact answer if run long enough in one trial.", "They estimate by random sampling; the error shrinks with the number of samples."),
                           ("Monte Carlo estimates need a model's equations to be solved.", "They need only the ability to sample, which is why they apply to hard integrals.")],
    "Large Language Model": [("A large language model looks facts up in a database as it answers.", "It generates from learned weights unless it is connected to retrieval."),
                             ("A large language model is trained on labelled question-answer pairs only.", "Pretraining predicts the next token on unlabelled text; labelled data comes in later stages.")],
    "Contrastive Learning": [("Contrastive learning needs a class label for each example.", "It pulls matching pairs together and pushes others apart, which can be done without labels."),
                             ("Contrastive learning only pushes examples apart.", "It also pulls positive pairs together.")],
    "Principal Component Analysis": [("PCA selects the original features that are most important.", "PCA builds new features, linear combinations of the old, ordered by the variance they explain."),
                                     ("PCA is a supervised method that uses the labels.", "PCA uses only the data's variance, not labels.")],
    "Support Vector Machine": [("A support vector machine uses every training point to define the boundary.", "Only the support vectors, the points nearest the boundary, define it."),
                               ("A support vector machine minimises the margin.", "It maximises the margin between the classes.")],
    "K-Means Clustering": [("K-means finds the number of clusters by itself.", "The number of clusters k is chosen in advance."),
                           ("K-means always reaches the same clusters.", "It depends on the initial centres and can end in different local optima.")],
    "Decision Tree": [("A deeper decision tree always generalises better.", "A deeper tree fits the training data more closely and tends to overfit."),
                      ("A decision tree needs its features to be scaled.", "Splits compare one feature to a threshold, so scaling does not matter.")],
    "Random Forest": [("A random forest is one very deep tree.", "It is an ensemble of many trees trained on random samples and features."),
                      ("The trees of a random forest are trained one after another to fix errors.", "Its trees are independent; sequential error correction is boosting.")],
    "Logistic Regression": [("Logistic regression predicts a continuous value.", "It predicts a probability of a class through a sigmoid and is used for classification."),
                            ("Logistic regression is a non-linear decision boundary by default.", "Its decision boundary is linear in the features.")],
    "Regularization": [("Regularisation reduces the training error.", "Regularisation penalises complexity to lower the error on new data, usually at some cost in training error."),
                       ("A larger regularisation strength always improves the model.", "Too strong a penalty underfits.")],
    "Cross-Validation": [("Cross-validation trains one model on all of the data once.", "It trains on several splits and tests each on the part left out."),
                         ("Cross-validation is used to tune on the final test set.", "The test set must stay untouched; cross-validation uses the training data.")],
    "Knowledge Distillation": [("Distillation copies the weights of the large model into the small one.", "The small model is trained to match the large model's outputs, not to copy its weights."),
                               ("Distillation needs the original labelled training data to work at all.", "A student can learn from the teacher's outputs on unlabelled inputs.")],
    "Retrieval-Augmented Generation": [("Retrieval-augmented generation retrains the model on the documents.", "The documents are fetched at question time and put into the prompt; the weights do not change."),
                                       ("Retrieval removes the possibility of a wrong answer.", "The model can still misread or ignore what was retrieved.")],
    "Beam Search": [("Beam search always finds the most probable sequence.", "It keeps only the best few partial sequences, so it can miss the best one."),
                    ("Beam search with a beam of one is random sampling.", "A beam of one is greedy decoding, which is deterministic.")],
    "Transfer Learning": [("Transfer learning requires the same task in the new domain.", "It reuses what a model learned on one task or domain for a different one."),
                          ("Transfer learning always improves the result.", "A poor match between source and target can give negative transfer.")],
    "Reward Model": [("A reward model is the policy that generates the answers.", "A reward model scores answers; the policy is a separate model optimised against it."),
                     ("A reward model is trained on correct answers only.", "It is trained on comparisons of which answer people preferred.")],
    "Direct Preference Optimization": [("DPO trains a separate reward model and then runs reinforcement learning.", "DPO optimises the policy directly on the preferences, with no separate reward model or RL loop."),
                                       ("DPO needs no preference data.", "It learns from pairs of preferred and rejected answers.")],
    "Reward Hacking": [("Reward hacking means the model is rewarded for cheating on purpose.", "The model exploits flaws in the reward signal; no intent is involved."),
                       ("Reward hacking is solved by training for longer.", "More optimisation against a flawed reward usually makes it worse.")],
    "Chain-of-Thought": [("Chain-of-thought changes the weights of the model.", "It is a prompting method; the weights stay as they are."),
                         ("A chain of thought always shows how the model really decided.", "The written reasoning may not be the process that produced the answer.")],
    "Mixture of Experts": [("Every expert processes every token.", "A router sends each token to a few experts only."),
                           ("A mixture of experts has fewer parameters than a dense model of the same quality.", "It has more parameters in total; fewer are active per token.")],
    "FlashAttention": [("FlashAttention approximates attention to make it faster.", "It computes exact attention with a memory-aware tiling that avoids storing the full matrix."),
                       ("FlashAttention reduces the number of attention computations.", "It does the same arithmetic; the saving is in memory traffic.")],
    "Grouped-Query Attention": [("Grouped-query attention uses one key and value for all heads.", "Groups of query heads share a key and value head; one for all is multi-query attention."),
                                ("Grouped-query attention adds heads to improve quality.", "It cuts key-value heads to shrink the cache at a small cost in quality.")],
}


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


RECORDS = [{"id": f"{_slug(concept)}-{number}", "concept": concept, "text": text, "remediation": remediation, "provenance": PROVENANCE, "reviewed": False}
           for concept, rows in _SOURCE.items() for number, (text, remediation) in enumerate(rows, 1)]
BY_ID = {record["id"]: record for record in RECORDS}
BY_CONCEPT: dict = {}
for _record in RECORDS:
    BY_CONCEPT.setdefault(_record["concept"], []).append(_record)


def _norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", str(text).lower()))


def identify(concept, chosen_text):
    """The record of `concept` whose text the learner picked, or None."""
    wanted = _norm(chosen_text)
    return next((r for r in BY_CONCEPT.get(concept, ()) if _norm(r["text"]) == wanted), None)


def texts(concept):
    return [r["text"] for r in BY_CONCEPT.get(concept, ())]
