"""Negative controls: short documents from other fields that use words PreReqAI's registry also knows ("transformer", "dropout", "attention", "regularization", "embedding"). A paper that says nothing about
machine learning must produce no machine-learning concept and no machine-learning prerequisite; each control is a generated PDF run through the production pipeline. They are hand-written (AI-authored,
provisional) and few: they guard against a regression of the domain rule, they do not measure how well it generalises to real non-ML papers."""
import os
import tempfile

CONTROLS = {
    "power-grid": ["Transformer Faults in Power Grids", "1 Introduction",
                   "Power transformer faults in substations are costly. The transformer winding overheats and the transformer oil degrades.",
                   "A transformer with high load fails early. The residual stress of the tank is low.",
                   "Regularization of the grid by the state is discussed. The transformer is inspected yearly.",
                   "2 Method", "We measure transformer temperature with sensors and compare transformer ratings across substations."],
    "student-dropout": ["Student Dropout in Universities", "1 Introduction",
                        "Student dropout in universities is rising. Dropout rates rose after the pandemic.",
                        "Dropout is highest in the first year. Attention to students matters, and attention from teachers.",
                        "The embedding of students in the community helps. Overfitting of curricula to exams is a concern.",
                        "2 Method", "We survey dropout across departments and relate dropout to attention from advisers."],
}


NEUTRAL_PADDING = ["We describe the study design, the data collection and the analysis in the sections that follow.",
                   "The results are discussed with their limits, and the conclusions are stated at the end of the paper."]  # field-neutral sentences, so a control is as long as a short paper


def _pdf(lines):
    import pymupdf  # a runtime requirement, unlike reportlab

    handle, path = tempfile.mkstemp(suffix=".pdf")
    os.close(handle)
    document = pymupdf.open()
    page, y = document.new_page(), 52
    for line in [*lines, *NEUTRAL_PADDING]:
        page.insert_text((50, y), line, fontsize=11)
        y += 16
    document.save(path)
    document.close()
    return path


def evaluate(controls=None):
    """{"controls": {name: {"concepts": [...], "prerequisites": [...]}}, "clean": share of controls with neither}."""
    from backend.pipeline import ResearchPaperPipeline

    found = {}
    for name, lines in (controls or CONTROLS).items():
        path = _pdf(lines)
        try:
            paper = ResearchPaperPipeline().run(path).paper
        finally:
            os.remove(path)
        found[name] = {"concepts": [c.name for c in paper.concepts], "prerequisites": [p.concept for p in paper.prerequisites]}
    clean = sum(1 for row in found.values() if not row["concepts"] and not row["prerequisites"])
    return {"controls": found, "clean": clean / len(found) if found else 1.0}


# Further documents from other fields that reuse words of the registry, and two machine-learning positives that must still be read. Hand-written (AI-authored, provisional).
CONTROLS.update({
    "neuroscience": ["Hippocampal Neural Networks and Attention in Mice", "1 Introduction",
                     "Neural networks in the hippocampus encode space. Selective attention modulates neural firing in cortex.",
                     "The concentration gradient of dopamine drives learning. Reinforcement of behaviour follows reward in mice.",
                     "2 Method", "We recorded neurons and measured the gradient across layers of cortex and the probability of firing."],
    "linguistics": ["Language Models in Historical Linguistics", "1 Introduction",
                    "A language model of Old English grammar is proposed by linguists. Embedding of words in sentences, attention to syntax and transformer verbs are studied.",
                    "2 Method", "We annotate fine-tuning of dialects and the training of scribes."],
    "finance": ["Portfolio Risk Optimization", "1 Introduction",
                "We study convex optimization of a portfolio. The probability of loss and the expected value are estimated by Monte Carlo simulation.",
                "Linear regression of returns on factors gives the loss function. Gradient of the objective is computed analytically.",
                "2 Method", "We fit a regression model by least squares and report standard errors."],
    "education": ["Teacher Attention and Classroom Learning", "1 Introduction",
                  "Teacher attention shapes student learning. Attention to pupils with low reading scores improves reinforcement of skills.",
                  "2 Method", "We observe the training of teachers and the embedding of reading in the curriculum."],
    "ecology": ["Gradient Analysis of Forest Transformers", "1 Introduction",
                "Species richness follows an environmental gradient. Attention to rare species matters.",
                "2 Method", "We measure the gradient of soil moisture and the dropout of seedlings."],
    "psychology": ["Selective Attention and Memory Embedding", "1 Introduction",
                   "Selective attention and working memory are studied. Participants show attention lapses and reinforcement learning of habits in behavioural trials.",
                   "2 Method", "We recorded reaction time and the learning rate of participants."],
    "electronics": ["Transformer Design for Switching Supplies", "1 Introduction",
                    "The transformer core saturates under load. Dropout of the supply voltage and regularization of the output are measured.",
                    "2 Method", "We test the transformer winding and the gradient of temperature."],
    "history": ["Attention and Training in Medieval Guilds", "1 Introduction",
                "Guild training of apprentices drew the attention of the town. The embedding of guilds in civic life is studied.",
                "2 Method", "We read charters on fine-tuning of wages and the dropout of apprentices."],
    "law": ["Regularization of Contracts", "1 Introduction",
            "Regularization of informal contracts by the state is discussed. Attention to precedent and the training of judges matter.",
            "2 Method", "We read cases on the probability of appeal."],
    "chemistry": ["Gradient Elution of Peptides", "1 Introduction",
                  "Peptides are separated by gradient elution. The attention of the analyst, the optimization of the column and the probability of co-elution matter.",
                  "2 Method", "We fit a regression model of retention time."],
})
# Cross-domain controls added after an HPC paper on the Message Passing Interface was read as a graph-network paper (the concept "Message Passing"): documents from computing, physics and other fields that reuse a registry
# name or alias in another sense. Hand-written (AI-authored, provisional); they guard against a regression, they do not measure generalisation.
def _doc(title, *sentences):
    return [title, "1 Introduction", *sentences, "2 Method", "We evaluate the approach on benchmarks and report the results."]


CONTROLS.update({
    "hpc-mpi": _doc("Scalable Stencil Codes on Clusters", "We parallelise a stencil code with the Message Passing Interface on a cluster. Each rank exchanges halo cells by message passing.",
                    "The Message Passing Interface collectives dominate the runtime. Message passing latency limits the speed-up."),
    "distributed-actors": _doc("Reliable Message Passing in Distributed Systems", "Message passing between processes needs reliable delivery. Message passing semantics, message ordering and agents are studied.",
                               "Agent based message passing in actors."),
    "os-kernel": _doc("Kernel Scheduling in Operating Systems", "The Linux kernel schedules threads. Kernel modules and the kernel scheduler affect latency; the kernel page cache is tuned.", "Kernel preemption and kernel locks are studied."),
    "thermodynamics": _doc("Entropy Production in Heat Engines", "Entropy production in a heat engine bounds efficiency. The entropy of the working fluid rises; entropy flux across the wall is measured.",
                           "Free energy and entropy balance are derived."),
    "database-pooling": _doc("Connection Pooling in Databases", "Connection pooling reduces latency. A pooling layer manages the pool of connections; pooling size and batch size are tuned.",
                             "Batch processing of queries and caching are studied."),
    "signal-filters": _doc("Convolution in Digital Filters", "Convolution of a signal with a filter kernel is computed by FFT. The convolution theorem and the kernel size matter; the filter kernel is symmetric.",
                           "Convolution and pooling of samples reduce noise."),
    "graph-theory": _doc("Planar Graphs and Colouring", "A graph is planar when it embeds in the plane. Node colouring and edge colouring of the graph are studied; message passing between nodes is a routing model.",
                         "Graph nodes and edges, the graph Laplacian."),
    "cooking": _doc("Reinforcement of Dough Structure", "Gluten reinforcement of dough improves texture. The training of bakers and the gradient of oven temperature matter; attention to proofing is key.", "Dropout of bubbles."),
})
POSITIVE_CONTROLS = {
    "ml-short": ["Fine-Tuning a Transformer Language Model", "1 Introduction",
                 "We fine-tune a pre-trained transformer model with the Adam optimizer and stochastic gradient descent on the training set.",
                 "Self-attention layers and softmax outputs are trained with the cross-entropy loss and a small learning rate.",
                 "2 Method", "Backpropagation updates the parameters of the neural network, and dropout reduces overfitting."],
    "gnn-short": ["Graph Neural Networks for Molecules", "1 Introduction", "We use a graph neural network whose layers perform message passing between neighbouring nodes. Message passing aggregates node features.",
                  "Node embeddings are learned by message passing with a learning rate of 0.01 and the Adam optimizer.", "2 Method", "Training uses backpropagation and a cross-entropy loss."],
    "gnn-bare-alias": ["Molecular Property Prediction", "1 Introduction", "Each layer of the GNN performs message passing over the molecular graph. Message passing is repeated for three rounds.",
                       "2 Method", "We train the neural network with stochastic gradient descent."],
}


# Controls for the registry-wide guard on ordinary-word concepts (Tokenization, Fine-Tuning, Large Language Model; ml_expansion.AMBIGUOUS). AI-authored, provisional, few: they show the guard works on these
# fields, not that every ordinary-word concept of the registry is covered.
CONTROLS.update({
    "payments-tokenization": ["Payment Tokenization in Retail", "1 Introduction", "Tokenization replaces card numbers with tokens. The tokenizer service stores the vault mapping and tokenization reduces PCI scope.",
                              "2 Method", "We evaluate tokenization latency and the fine-tuning of the vault cache. Entropy of the tokens is audited."],
    "lexicography": ["A Language Model of Old English", "1 Introduction", "Philologists compile a language model of Old English from manuscripts. The BERT manuscript and the GPT of an ancient scribe are described.",
                     "2 Method", "We fine-tune the engine of a printing press and compare the corpus of manuscripts."],
})
POSITIVE_CONTROLS.update({
    "ml-tokenization": ["Subword Tokenization for Language Models", "1 Introduction", "We train a byte-pair encoding tokenizer on the corpus of a large language model. Subword tokenization of the input text shortens sequences.",
                        "2 Method", "We then fine-tune the pre-trained language model with supervised fine-tuning on a downstream task."],
})
