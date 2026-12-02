ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS account_session_version integer NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS public.company_email_changes (
    company_id uuid PRIMARY KEY REFERENCES public.companies(id) ON DELETE CASCADE,
    email text NOT NULL,
    proof text NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0
);

ALTER TABLE public.company_email_changes ENABLE ROW LEVEL SECURITY;
