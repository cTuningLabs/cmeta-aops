:: Need to fix : in paths - set MLPERF_FORK to the GitHub owner of a fork without them
:: https://mlperf-dashboard-final-50577619532.us-west1.run.app/

cxt clone-git https://github.com/%MLPERF_FORK%/inference_results_v6.0 ^
    --cache ^
    --cache_repo=my-cache-repo ^
    --path=x:\work\mlperf-inference-results\v6.0 ^
    --cache-extra-params.version=6.0 ^
    --cache-extra-params.name=mlperf-inference-results ^
    --cache-extra-tags=mlperf,inference,results,github ^
    -j ^
    --update
