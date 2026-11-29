"""One curated, freely available study link for each of the 63 registry concepts that had none (the 53 newer concepts already carry theirs in concepts/ml_expansion.py).

(title, provider, url, hours). Where no single source teaches one concept, the chapter or course that does is named; hours are a reading and exercise estimate, not a measured figure. Every
link is a long-lived page of a university course, a book's own site or an arXiv identifier."""
_DL = "https://www.deeplearningbook.org/contents/"
_CS224N = ("Stanford CS224n: Natural Language Processing with Deep Learning", "Stanford University", "https://web.stanford.edu/class/cs224n/")
_CS231N = ("Stanford CS231n: Deep Learning for Computer Vision", "Stanford University", "https://cs231n.github.io/")
_RL = ("Reinforcement Learning: An Introduction (Sutton and Barto)", "Sutton and Barto", "http://incompleteideas.net/book/the-book-2nd.html")
_ISLR = ("An Introduction to Statistical Learning", "James, Witten, Hastie and Tibshirani", "https://www.statlearning.com/")


def _arxiv(title, number, hours=4):
    return (title, "arXiv", f"https://arxiv.org/abs/{number}", hours)


CORE_RESOURCES = {
    "Self-Attention": (*_CS224N, 6), "Cross-Attention": (*_CS224N, 4), "Multi-Head Attention": _arxiv("Attention Is All You Need", "1706.03762", 6),
    "Positional Encoding": _arxiv("Attention Is All You Need", "1706.03762", 3), "Layer Normalization": _arxiv("Layer Normalization", "1607.06450", 3),
    "Residual Connection": _arxiv("Deep Residual Learning for Image Recognition", "1512.03385", 4), "Feed Forward Network": ("Deep Feedforward Networks", "Goodfellow, Bengio and Courville", _DL + "mlp.html", 4),
    "Softmax": ("Deep Feedforward Networks (output units)", "Goodfellow, Bengio and Courville", _DL + "mlp.html", 2), "Gradient Descent": ("Numerical Computation", "Goodfellow, Bengio and Courville", _DL + "numerical.html", 3),
    "Backpropagation": ("Back-Propagation and Other Differentiation Algorithms", "Goodfellow, Bengio and Courville", _DL + "mlp.html", 4), "Convolutional Neural Network": (*_CS231N, 6),
    "Batch Normalization": _arxiv("Batch Normalization", "1502.03167", 3), "Dropout": ("Dropout: A Simple Way to Prevent Neural Networks from Overfitting", "JMLR", "https://jmlr.org/papers/v15/srivastava14a.html", 3),
    "Recurrent Neural Network": ("Sequence Modeling: Recurrent and Recursive Nets", "Goodfellow, Bengio and Courville", _DL + "rnn.html", 5), "Adam Optimizer": _arxiv("Adam: A Method for Stochastic Optimization", "1412.6980", 3),
    "Large Language Model": (*_CS224N, 8), "Cross-Entropy Loss": ("Machine Learning Basics (maximum likelihood and cross-entropy)", "Goodfellow, Bengio and Courville", _DL + "ml.html", 3),
    "Maximum Likelihood Estimation": ("Machine Learning Basics (maximum likelihood estimation)", "Goodfellow, Bengio and Courville", _DL + "ml.html", 3), "Overfitting": (*_ISLR, 3),
    "Embedding": _arxiv("Efficient Estimation of Word Representations in Vector Space", "1301.3781", 3), "Fine-Tuning": (*_CS224N, 5),
    "Monte Carlo Method": ("Monte Carlo Methods", "Goodfellow, Bengio and Courville", _DL + "monte_carlo.html", 4), "Variational Autoencoder": _arxiv("Auto-Encoding Variational Bayes", "1312.6114", 5),
    "Generative Adversarial Network": _arxiv("Generative Adversarial Networks", "1406.2661", 4), "Variational Inference": _arxiv("Variational Inference: A Review for Statisticians", "1601.00670", 6),
    "Parameter-Efficient Fine-Tuning": _arxiv("LoRA: Low-Rank Adaptation of Large Language Models", "2106.09685", 3), "LoRA": _arxiv("LoRA: Low-Rank Adaptation of Large Language Models", "2106.09685", 3),
    "Reinforcement Learning from Human Feedback": _arxiv("Training language models to follow instructions with human feedback", "2203.02155", 5),
    "Proximal Policy Optimization": _arxiv("Proximal Policy Optimization Algorithms", "1707.06347", 4), "Contrastive Learning": _arxiv("A Simple Framework for Contrastive Learning of Visual Representations", "2002.05709", 4),
    "Tokenization": (*_CS224N, 2), "Vision Transformer": _arxiv("An Image is Worth 16x16 Words", "2010.11929", 4), "Diffusion Model": _arxiv("Denoising Diffusion Probabilistic Models", "2006.11239", 6),
    "Forward Process": _arxiv("Denoising Diffusion Probabilistic Models", "2006.11239", 3), "Reverse Process": _arxiv("Denoising Diffusion Probabilistic Models", "2006.11239", 3),
    "Noise Schedule": _arxiv("Improved Denoising Diffusion Probabilistic Models", "2102.09672", 3), "Score Matching": _arxiv("Generative Modeling by Estimating Gradients of the Data Distribution", "1907.05600", 5),
    "U-Net": _arxiv("U-Net: Convolutional Networks for Biomedical Image Segmentation", "1505.04597", 3), "Reinforcement Learning": (*_RL, 10), "Bellman Equation": (*_RL, 4),
    "Policy Gradient": (*_RL, 4), "Value Function": (*_RL, 3), "Q-Learning": (*_RL, 3), "Actor-Critic": _arxiv("Asynchronous Methods for Deep Reinforcement Learning", "1602.01783", 4),
    "Graph Neural Network": _arxiv("Semi-Supervised Classification with Graph Convolutional Networks", "1609.02907", 5), "Message Passing": _arxiv("Neural Message Passing for Quantum Chemistry", "1704.01212", 4),
    "Graph Convolution": _arxiv("Semi-Supervised Classification with Graph Convolutional Networks", "1609.02907", 4), "Graph Attention Network": _arxiv("Graph Attention Networks", "1710.10903", 4),
    "Node Embedding": _arxiv("node2vec: Scalable Feature Learning for Networks", "1607.00653", 3), "Principal Component Analysis": (*_ISLR, 3), "Support Vector Machine": (*_ISLR, 4),
    "K-Means Clustering": (*_ISLR, 2), "Decision Tree": (*_ISLR, 3), "Random Forest": (*_ISLR, 3), "Logistic Regression": (*_ISLR, 3), "Regularization": (*_ISLR, 3), "Cross-Validation": (*_ISLR, 2),
    "Knowledge Distillation": _arxiv("Distilling the Knowledge in a Neural Network", "1503.02531", 3), "Retrieval-Augmented Generation": _arxiv("Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks", "2005.11401", 4),
    "Beam Search": (*_CS224N, 2), "Autoencoder": ("Autoencoders", "Goodfellow, Bengio and Courville", _DL + "autoencoders.html", 4),
    "Self-Supervised Learning": ("Contrastive Representation Learning", "Lilian Weng", "https://lilianweng.github.io/posts/2021-05-31-contrastive/", 4),
    "Transfer Learning": ("Representation Learning (transfer learning)", "Goodfellow, Bengio and Courville", _DL + "representation.html", 3),
}
