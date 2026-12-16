cxt clone-git https://github.com/vllm-project/vllm.git ^
    --cache ^
    --cache_repo=my-cache-repo ^
    --path=x:\work\vllm\v0.11.2 ^
    --tag=v0.11.2 ^
    --cache-extra-params.version=0.11.2 ^
    --cache-extra-params.name=vllm-src ^
    --cache-extra-tags=vllm,src,github ^
    -j ^
    --update
