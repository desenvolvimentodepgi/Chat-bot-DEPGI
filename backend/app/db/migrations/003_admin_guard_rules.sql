-- ==============================================================================
-- Migration: 003_admin_guard_rules.sql
-- Descrição: Regra de integridade estrita que impede a desativação ou
--            rebaixamento do único administrador ativo da instituição.
-- ==============================================================================

CREATE OR REPLACE FUNCTION public.check_last_admin_integrity()
RETURNS TRIGGER AS $$
DECLARE
    active_admins_count INT;
BEGIN
    -- Se um administrador estiver sendo desativado ou tendo seu papel rebaixado
    IF OLD.role = 'admin' AND (NEW.status = 'deactivated' OR NEW.role <> 'admin') THEN
        SELECT COUNT(*) INTO active_admins_count
        FROM public.profiles
        WHERE role = 'admin' AND status = 'active' AND id <> OLD.id;

        IF active_admins_count < 1 THEN
            RAISE EXCEPTION 'Operação negada: não é permitido desativar ou rebaixar o único administrador ativo da EMSERH.';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_last_admin_removal ON public.profiles;

CREATE TRIGGER trg_prevent_last_admin_removal
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.check_last_admin_integrity();
