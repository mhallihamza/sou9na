-- Keep the scheduled queue compatible with the previous release.
CREATE TABLE IF NOT EXISTS public.manual_workflow_jobs (
    LIKE public.daily_workflow_jobs INCLUDING DEFAULTS INCLUDING CONSTRAINTS,
    batch_id text NOT NULL,
    PRIMARY KEY (batch_id, company_id)
);
ALTER TABLE public.manual_workflow_jobs ENABLE ROW LEVEL SECURITY;
CREATE UNIQUE INDEX IF NOT EXISTS manual_workflow_one_running
    ON public.manual_workflow_jobs (state) WHERE state = 'running';
