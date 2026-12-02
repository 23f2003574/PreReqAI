"""Two more questions for each of the sixteen mathematical subtopics (math_quiz.py), so every subtopic has four: mastery needs six correct answers, and with two questions a learner meets each one three times.

Written by an AI assistant, checked only by the structural validator (backend/tutor/quiz_validation.py); NO human has reviewed the wording or the mathematics, and the questions are marked as such in `quiz_validation.PROVENANCE`.
Same row format as math_quiz._ROWS: (subtopic, [(question, answer, difficulty, explanation)]); the subject is the one the subtopic already has."""
DEPTH_ROWS = {
    "Expectation of a random variable": [
        ("Is E[aX + b] equal to a E[X] + b for constants a and b?", "Yes: expectation is linear, so constants come out of it and the shift b is simply added.", "Medium",
         "Linearity of expectation holds for any random variable, which is why the mean of a rescaled and shifted variable is the rescaled and shifted mean."),
        ("For a fair six-sided die, what is the expectation of one roll?", "3.5, the sum of each face times one sixth.", "Easy",
         "E[X] = (1 + 2 + 3 + 4 + 5 + 6) / 6 = 3.5, a value the die can never actually show: an expectation need not be a possible outcome.")],
    "Sampling from a distribution (x ~ D)": [
        ("If x is drawn from D twice, are the two draws always equal?", "No: each draw is random, so two draws from the same distribution are generally different numbers.", "Easy",
         "Both come from the same distribution, but each is a fresh random value unless the distribution puts all its probability on one point."),
        ("Why is a sample mean a random quantity even when D is fixed?", "Because it is computed from random draws, so a new set of draws gives a slightly different mean.", "Medium",
         "The distribution is fixed but the sample is not; the spread of the sample mean shrinks as the number of draws grows.")],
    "Conditional probability": [
        ("If x and y are independent, what is p(y | x)?", "It equals p(y): knowing x does not change the probability of y.", "Medium",
         "Independence is exactly the statement that conditioning on x leaves the distribution of y unchanged, so p(x, y) = p(x) p(y)."),
        ("Does p(y | x) have to equal p(x | y)?", "No: the two conditionals are different quantities in general, related through Bayes' rule.", "Medium",
         "p(y | x) p(x) = p(x | y) p(y), so the two are equal only when p(x) = p(y); confusing them is a common error.")],
    "Softmax and normalised exponentials": [
        ("What happens to every softmax output if the same constant is added to all the scores?", "Nothing: the outputs are unchanged, because the constant cancels between numerator and denominator.", "Medium",
         "Adding c multiplies every exponential by e^c, which cancels in the ratio; implementations subtract the largest score for numerical stability using this fact."),
        ("What is the sum of the softmax outputs over all classes?", "Exactly one, which is why they can be read as probabilities.", "Easy",
         "Each output is its exponential divided by the sum of all the exponentials, so adding them gives the sum divided by itself.")],
    "Gaussian distribution": [
        ("Which two numbers fully describe a one-dimensional Gaussian?", "Its mean and its variance (or standard deviation) fully describe it.", "Easy",
         "The mean sets where the bell is centred and the variance how wide it is; N(mu, sigma squared) is written with those two."),
        ("About how much probability does a Gaussian put within one standard deviation of its mean?", "About 68 percent of the probability lies within one standard deviation of the mean.", "Medium",
         "The 68-95-99.7 rule: roughly 68 percent within one standard deviation, 95 percent within two and 99.7 percent within three.")],
    "Variance and covariance": [
        ("What is the variance of a constant?", "Zero, because a constant never differs from its own mean.", "Easy",
         "Variance is the expected squared distance from the mean, and a constant is always exactly at its mean."),
        ("What does a positive covariance between two variables say?", "They tend to be above their means together and below their means together.", "Medium",
         "Covariance is the expected product of the two deviations from the means: positive when the deviations usually share a sign, negative when they usually do not.")],
    "Kullback-Leibler divergence": [
        ("Can the KL divergence from P to Q be negative?", "No: it is zero or positive, and zero only when P and Q are the same distribution.", "Easy",
         "Gibbs' inequality guarantees KL(P || Q) is at least zero, which is why it can serve as a measure of how far Q is from P."),
        ("Is KL(P || Q) always equal to KL(Q || P)?", "No: the divergence is not symmetric, so the order of the two distributions matters.", "Medium",
         "The first argument is the one the average is taken over; swapping them changes which differences are penalised, so it is not a distance in the strict sense.")],
    "Cross-entropy and log-likelihood": [
        ("How does minimising cross-entropy relate to maximising log-likelihood for a classifier?", "They are the same objective: the cross-entropy against the labels is the negative average log-likelihood of the data.", "Medium",
         "With one-hot labels the cross-entropy reduces to minus the log of the probability given to the correct class, summed over the data."),
        ("What loss does a model get if it gives the correct class probability 1?", "Zero cross-entropy, because the log of one is zero.", "Easy",
         "Cross-entropy is minus the log of the probability assigned to the correct class, and it grows without bound as that probability approaches zero.")],
    "Logarithms and exponentials": [
        ("What is the log of a product, log(ab), in terms of log a and log b?", "log a plus log b: the logarithm turns products into sums.", "Easy",
         "This identity is why likelihoods, which are products over examples, are optimised as sums of log-probabilities."),
        ("What is the derivative of e^x?", "The derivative of e^x is e^x itself, so the exponential is unchanged by differentiating.", "Medium",
         "The exponential function is its own derivative, which keeps gradients of softmax and sigmoid expressions compact.")],
    "Sigmoid and logistic functions": [
        ("What range of values can the sigmoid output take?", "Strictly between zero and one, never reaching either end.", "Easy",
         "sigma(x) = 1 / (1 + e^-x) approaches 0 for very negative inputs and 1 for very positive ones without reaching either."),
        ("What is the sigmoid of zero?", "One half: the sigmoid of zero is exactly 0.5.", "Easy",
         "At x = 0 the exponential is 1, so sigma(0) = 1 / (1 + 1) = 0.5, the point where the function is steepest.")],
    "Gradients and partial derivatives": [
        ("In one gradient descent step, how is a parameter updated from its gradient and the learning rate?", "The learning rate times the gradient is subtracted from the parameter.", "Medium",
         "theta becomes theta minus eta times the gradient: a small step against the direction in which the loss rises fastest, with the learning rate eta setting the step size."),
        ("What does a partial derivative with respect to one parameter hold fixed?", "All the other parameters are held fixed at their current values.", "Medium",
         "It measures the effect of changing just that parameter while the others stay at their current values; the gradient collects all of them.")],
    "Integration": [
        ("What does a definite integral of a non-negative function over an interval give geometrically?", "The area under its curve over that interval.", "Easy",
         "The integral accumulates the function's values over the interval, which for a density gives the probability of that interval."),
        ("What must the integral of a probability density over its whole range equal?", "One: the whole density integrates to exactly one over its range.", "Easy",
         "A density is normalised so that total probability is one; this normalisation is what makes an unnormalised function a distribution after division by its integral.")],
    "Summation and product notation": [
        ("What does the sum from i = 1 to n of a_i mean?", "The total a_1 + a_2 + ... + a_n of all the terms from 1 to n.", "Easy",
         "The index below the sigma starts the run and the number above ends it; every term in between is added."),
        ("How can a product of many probabilities be turned into a sum?", "By taking logarithms: the log of a product is the sum of the logs.", "Medium",
         "This turns a product over examples into a sum of log-probabilities, which is numerically stable and easier to differentiate.")],
    "Matrix multiplication and transpose": [
        ("Can a matrix with 3 rows and 2 columns be multiplied by one with 4 rows and 5 columns?", "No: the number of columns of the first (2) must equal the number of rows of the second (4).", "Medium",
         "A product AB is defined only when the inner dimensions agree, and the result has the rows of A and the columns of B."),
        ("What does the transpose of a matrix do to its rows and columns?", "It swaps them: row i becomes column i.", "Easy",
         "Entry (i, j) of the transpose is entry (j, i) of the original, so an m by n matrix becomes n by m.")],
    "Vector norms and dot products": [
        ("What is the dot product of two perpendicular vectors?", "Zero: perpendicular vectors have a dot product of exactly zero.", "Easy",
         "The dot product equals the product of the lengths times the cosine of the angle between them, and the cosine of a right angle is zero."),
        ("What does the L2 norm of a vector measure?", "Its length: the square root of the sum of its squared entries.", "Easy",
         "It is the straight-line distance from the origin, and the square of it, the dot product of a vector with itself, is what an L2 penalty adds to a loss.")],
    "Optimisation objectives (argmin and argmax)": [
        ("What does argmax over a of f(a) return?", "The value of a at which f is largest, not the largest value of f.", "Easy",
         "max f(a) is the height of the peak and argmax f(a) is where the peak is; a classifier's prediction is the argmax of its output scores."),
        ("Can an objective have more than one argmin?", "Yes: if several parameter values reach the same smallest loss, all of them are minimisers.", "Medium",
         "Flat regions or symmetries give ties, so argmin is in general a set, and papers often write it as one element of that set.")],
}
