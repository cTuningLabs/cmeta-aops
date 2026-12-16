cx task run git-clone https://github.com/vllm-project/vllm.git --cache --cache_repo=my-cache-repo ^
    --path=x:\work\vllm\v0.14.0 ^
    --tag=v0.14.0 --cache-extra-params.version=0.14.0 --cache-extra-params.name=vllm-src --cache-extra-tags=vllm,src,github -j --update
