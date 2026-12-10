"""Domain controls: 21 short non-machine-learning documents from other fields (payments, medicine, statistics, ecology, economics, HPC, linguistics, ...) that reuse names or acronyms of the registry (SGD the currency,
PPO the insurance plan, RAG the status colour, PCA the pump, NeRF the game patch, a Gan river...) plus two genuine machine-learning documents that must still be read. Hand-written by an AI assistant on 2026-12-09 AFTER
the detector was examined, so they are TUNING data for the acronym rule (an acronym alone does not make a document technical), not an independent test; they are not reviewed by a person.

Known limits, visible in the results: statistics (maximum likelihood, logistic regression, cross-validation, overfitting), statistics shares its words with machine learning and still yields concepts; a decision tree, a random forest plot and an economist's value function are homonyms that now need their own machine-learning context (Concept.own_context) and yield none. Before the acronym rule 10 of the 21 documents were clean; the share is reported per field."""
import os

from .negative_controls import _pdf

CORPUS = {
    'payments-sgd': ('payments and finance', ['Cross-Border Settlement in Singapore Dollars', '1 Introduction', 'Banks settle SGD payments through the clearing system. The SGD leg of a trade settles on the same day.', 'Tokenization of card numbers protects merchants. The PPO plan of the employer pays claims.', '2 Method', 'We compare the SGD settlement time across banks and the cost of each payment rail.']),
    'health-insurance': ('payments and finance', ['Preferred Provider Organization Plans and Costs', '1 Introduction', 'A PPO lets members see out-of-network doctors. The PPO premium is higher than an HMO premium.', 'Members of a PPO pay a deductible. Attention to network rules lowers cost.', '2 Method', 'We compare PPO and HMO claims in a regional insurer and report the average deductible.']),
    'media-cnn': ('natural-language usage', ['Television Coverage of Elections', '1 Introduction', 'CNN and other channels covered the election night. CNNs ratings rose during the count.', 'The anchor of CNN read the results. Viewers gave attention to the map.', '2 Method', 'We coded hours of CNN coverage and counted how often each candidate appeared.']),
    'project-rag': ('general computer science', ['Red Amber Green Status Reporting in Projects', '1 Introduction', 'Project managers use RAG status to report risk. A RAG report marks each workstream red, amber or green.', 'RAG dashboards summarise progress for the board.', '2 Method', 'We reviewed RAG reports from forty projects and counted the late ones.']),
    'medicine-pca': ('medicine', ['Patient-Controlled Analgesia After Surgery', '1 Introduction', 'PCA pumps let patients dose their own pain relief. PCA reduces nurse workload.', 'Dropout from the trial was low. The PCA protocol limits the hourly dose.', '2 Method', 'We recorded PCA use over 48 hours and the pain scores of each patient.']),
    'statistics-mle': ('statistics', ['Maximum Likelihood Estimation of Survival Curves', '1 Introduction', 'We estimate survival curves by maximum likelihood. The MLE of the hazard is the event count divided by exposure.', 'Logistic regression gives odds ratios for each risk factor. Cross-validation checks the fit of the model.', '2 Method', 'We fit logistic regression and report confidence intervals. Overfitting is limited by the small number of predictors.']),
    'epidemiology': ('statistics', ['Decision Trees and Risk Scores in Epidemiology', '1 Introduction', 'A decision tree of clinical rules triages patients. The decision tree has four branches and a random sample of clinics was used.', 'Random forest ecology plots were mapped by rangers.', '2 Method', 'We follow each branch of the decision tree by hand and tabulate outcomes by clinic.']),
    'forestry': ('ecology', ['Random Forest Plots and Tree Cover', '1 Introduction', 'A random forest plot is a sample of woodland. Each random forest plot covers one hectare.', 'Embedding of the plots in a regional grid was done by surveyors. Dropout of seedlings was recorded.', '2 Method', 'We measured tree cover in every random forest plot and report mean canopy height.']),
    'topology': ('mathematics', ['Embeddings of Surfaces in Three-Space', '1 Introduction', 'An embedding of a surface into three-space is an injective map. The embedding of the torus is standard.', 'Gradient of the height function is used. The Euler characteristic is computed.', '2 Method', 'We classify embeddings of knots by the gradient of the distance function and a residual homology group.']),
    'economics-value': ('economics', ['The Value Function in Household Economics', '1 Introduction', 'The value function of a household gives lifetime utility. The Bellman equation is solved by dynamic programming.', 'Policy gradient between regions is a public policy topic. Reinforcement of norms is slow.', '2 Method', 'We solve the Bellman equation for a household and plot the value function over wealth.']),
    'hpc-mpi': ('HPC', ['Message Passing on Supercomputers', '1 Introduction', 'Message passing between nodes limits scaling. MPI implementations differ in latency.', 'Residual connection of nodes to the fabric is checked. Graph partitioning balances load.', '2 Method', 'We time message passing between nodes and report the latency of each interconnect.']),
    'linguistics-tokens': ('linguistics', ['Tokenization in Morphological Analysis', '1 Introduction', 'Tokenization splits text into words in corpus linguistics. The tokenizer of the corpus handles clitics.', 'Byte-pair encoding of names was studied by philologists. Attention to stress marks varies.', '2 Method', 'We compare tokenization rules of four annotated corpora and measure agreement of annotators.']),
    'audio-cs': ('general computer science', ['Signal Filtering with Convolution in Audio', '1 Introduction', 'Convolution of an impulse response with a signal gives the filtered signal. The convolution kernel is short.', 'Depthwise separable filters in hardware are rare. A skip connection in the circuit bypasses the amplifier.', '2 Method', 'We convolve recorded rooms with test signals and compare the spectrum before and after.']),
    'retail-attention': ('natural-language usage', ['Attention in Retail Displays', '1 Introduction', 'Shoppers give attention to bright displays. Attention drops after thirty seconds.', 'A self-attention questionnaire measured mood. Transfer of habits from store to store was seen.', '2 Method', 'We tracked eye movements of shoppers and counted fixations on each display.']),
    'chemistry-adam': ('natural-language usage', ['Adam and Eve Reaction Kinetics', '1 Introduction', 'Adam gave the lecture on reaction kinetics. The Adam group studies catalysts.', 'Dropout of catalysts from the surface was measured. Batch normalization of data units is routine.', '2 Method', 'We measured rates in each batch and normalised the temperature readings.']),
    'politics-reg': ('natural-language usage', ['Regularization of Informal Settlements', '1 Introduction', 'Regularization of land titles reduces conflict. Regularization programmes were launched by the ministry.', 'Weight decay of public trust was measured by surveys. Overfitting of rules to cases is a legal risk.', '2 Method', 'We reviewed land regularization programmes in five cities and the number of titles issued.']),
    'gaming-nerf': ('natural-language usage', ['Game Balance Patches and Nerfs', '1 Introduction', 'Developers nerf strong weapons in patches. The NeRF patch reduced the damage of one gun.', 'Players complained about each nerf. Fine tuning of numbers continues after release.', '2 Method', 'We compared win rates before and after each patch across forty thousand matches.']),
    'photography-clip': ('natural-language usage', ['Video Clip Editing for Documentaries', '1 Introduction', 'Editors cut each clip to fit the story. A CLIP model of the sequence is drawn on paper.', 'The contrastive lighting of scenes was praised. Diffusion of the light in the studio was soft.', '2 Method', 'We timed the cutting of every clip in six documentaries and the number of cuts per minute.']),
    'geology-gan': ('natural-language usage', ['Gans and Rivers in Sediment Transport', '1 Introduction', 'The Gan river carries sediment to the delta. Forward process of erosion is slow.', 'Reverse process of deposition occurs in floods. Noise from instruments was removed.', '2 Method', 'We sampled sediment in the Gan river each month and measured grain size.']),
    'history-bert': ('natural-language usage', ['Bert and the Printers of the Sixteenth Century', '1 Introduction', 'Bert Hall studied printing houses. The GPT of the guild records is unknown.', 'A transformer of the press mechanism was patented. Tokenization of coin dies was a minting term.', '2 Method', 'We read guild records from three towns and counted apprentices per workshop.']),
    'telecom-attention': ('general computer science', ['Mobile Network Handover Policies', '1 Introduction', 'Policy gradient of signal strength triggers a handover. Value function of cell load is monitored.', 'Beam search for the strongest antenna beam is run by the base station. Dropout of calls is counted.', '2 Method', 'We logged handovers in a city network and report call dropout by cell.']),
    'ml-positive-1': ('ML positive', ['Attention Is Used in Transformer Language Models', '1 Introduction', 'We train a Transformer with self-attention and a softmax over keys.', 'Dropout and layer normalization regularize training with gradient descent.', '2 Method', 'We fine-tune a large language model with LoRA and report cross-entropy loss.']),
    'ml-positive-2': ('ML positive', ['Graph Neural Networks with Message Passing', '1 Introduction', 'We use a graph neural network with message passing over node features.', 'Training uses backpropagation and the Adam optimizer.', '2 Method', 'We evaluate graph convolution against a graph attention network on node classification.']),
}
POSITIVE = {"ml-positive-1": {"Transformer", "Attention", "Softmax", "LoRA", "Large Language Model", "Fine-Tuning"}, "ml-positive-2": {"Graph Neural Network", "Message Passing", "Backpropagation", "Graph Attention Network"}}


def evaluate(corpus=None):
    """{"documents", "negatives", "clean", "clean_share", "by_field": {field: {documents, clean}}, "leaks": {name: concepts}, "positives_kept": share of the expected concepts of the ML positives that are found}."""
    from backend.pipeline import ResearchPaperPipeline

    found = {}
    for name, (field, lines) in (corpus or CORPUS).items():
        path = _pdf(lines)
        try:
            paper = ResearchPaperPipeline().run(path).paper
        finally:
            os.remove(path)
        found[name] = (field, [c.name for c in paper.concepts], [p.concept for p in paper.prerequisites])
    negatives = {n: v for n, v in found.items() if v[0] != "ML positive"}
    leaks = {n: v[1] for n, v in negatives.items() if v[1] or v[2]}
    fields: dict[str, dict] = {}
    for n, v in negatives.items():
        row = fields.setdefault(v[0], {"documents": 0, "clean": 0})
        row["documents"] += 1
        row["clean"] += n not in leaks
    expected = sum(len(s) for n, s in POSITIVE.items() if n in found)
    kept = sum(len(s & set(found[n][1])) for n, s in POSITIVE.items() if n in found)
    return {"documents": len(found), "negatives": len(negatives), "clean": len(negatives) - len(leaks), "clean_share": (len(negatives) - len(leaks)) / len(negatives) if negatives else 1.0,
            "by_field": fields, "leaks": leaks, "positives_kept": kept / expected if expected else 1.0}
