import os
from fishaudio import FishAudio
from fishaudio.utils import save

os.environ['FISH_API_KEY'] = '78f46cd6907e4f4ca2e0a21a26466fc3'

client = FishAudio()  # reads FISH_API_KEY


text = """This implementation also adopts many solutions proposed by XGBoost to improve the performance such as the regularized learning objective and Newton descent.
However, LightGBM introduces three new strategies to make training more efficient: a histogram-based split finding method, Exclusive Feature Bundling (EFB) and Gradient-based One-Side Sampling (GOSS). 
EFB employs heuristics to find groups of mutually exclusive features and merges them together, thus reducing the dimensionality of the dataset, while GOSS relies on gradients to sample at each iteration 
the most important dataset instances without changing the training set distribution. Each of these algorithms simplifies different aspects of the original minimization objective"""
text = "[excited] Hello! Welcome to Fish Audio. [laughing] This is my first AI-generated voice."

audio = client.tts.convert(text=text,
                           reference_id="0185da5af1c24ecf9471bd2efefa0f3d",
                           speed=1.1)
save(audio, "audio2.mp3")


