set -e
. "$HOME/.venvs/local-llm-lab/bin/activate"
python -m pip install --quiet numpy
python -c "import numpy; print('numpy=' + numpy.__version__)"
python -c "import torch,numpy as np; t=torch.randn(4,4,device='cuda'); a=t.cpu().numpy(); print('numpy_interop_ok=' + str(a.shape==(4,4)))"