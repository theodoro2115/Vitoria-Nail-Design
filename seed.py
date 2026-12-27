"""Conteúdo inicial, gravado apenas quando o banco está vazio. Tudo é editável no painel."""
from pathlib import Path

HERE = Path(__file__).parent / "seed"

DEFAULTS = {
    "whatsapp": "5511937027706",
    "instagram": "https://www.instagram.com/viiksnails/",
    "pinterest": "https://br.pinterest.com/",
    "studio_address": "",
    "studio_info": "",
    "studio_maps": "",
    "home_info": "Levamos o atendimento até você. Separe uma mesa com duas cadeiras, boa iluminação e uma tomada próxima. "
                 "O valor final e eventuais taxas de deslocamento são confirmados pela profissional na aprovação.",
    "about": "Há dois anos me dedico a transformar unhas em arte, unindo criatividade, técnica e muito carinho em cada detalhe. "
             "Para mim, fazer unhas é mais do que estética: é sobre autoestima, expressão e amor pelo que faço. "
             "Meu sonho é crescer cada vez mais nessa área.",
    "guide_extension": "O alongamento aumenta o comprimento e define o formato das unhas. A unha natural é preparada, "
                       "recebe o suporte escolhido (tips ou molde) e o produto de construção, e depois é lixada e finalizada.",
    "guide_techniques": "Tips: uma extensão pré-formada é colada à ponta da unha e coberta com o produto de construção.\n"
                        "Molde F1: a unha é construída com o apoio de um molde reutilizável, que dá o formato e é retirado após a secagem.",
    "guide_maintenance": "Com o crescimento natural, surge um espaço perto da cutícula. A manutenção preenche essa área, "
                         "corrige o formato e reforça a estrutura. O intervalo costuma ser de 15 a 25 dias; a profissional indica o ideal para você.",
    "guide_care": "Use luvas em tarefas com produtos químicos ou muito tempo na água.\nNão use as unhas como ferramenta.\n"
                  "Hidrate as cutículas diariamente.\nNão arranque o gel ou o alongamento: a remoção deve ser feita por profissional.\n"
                  "Em caso de dor, vermelhidão ou descolamento, avise a profissional e, se persistir, procure um médico.",
    "studio_enabled": "1", "home_enabled": "1", "home_fee_cents": "0",
    "slot_step": "30", "lead_min": "120", "max_days": "60", "travel_min": "30", "cleanup_min": "0", "code_hours": "24",
}
LABELS = {"slot_step": "Intervalo entre horários", "lead_min": "Antecedência mínima", "max_days": "Dias à frente",
          "travel_min": "Deslocamento", "cleanup_min": "Intervalo entre clientes", "code_hours": "Validade do código",
          "home_fee_cents": "Taxa de domicílio", "studio_enabled": "Atendimento no estabelecimento",
          "home_enabled": "Atendimento em domicílio"}

# nome, categoria, resumo, detalhes, preço (centavos; None = sob consulta), minutos, foto
SERVICES = [
    ("Esmaltação", "Mãos e pés", "Cor uniforme e brilho para renovar o visual rapidamente.",
     "Preparação da superfície, base, esmalte na cor escolhida e finalização. Não inclui cutilagem.", None, 30, "manicure"),
    ("Manicure", "Mãos e pés", "Cuidado completo das unhas das mãos.",
     "Formato, cutículas, hidratação e esmaltação tradicional.", 3500, 45, "manicure"),
    ("Pedicure", "Mãos e pés", "Cuidado completo das unhas dos pés.",
     "Formato, cutículas, hidratação e esmaltação tradicional.", 4000, 50, "pedicure"),
    ("Manicure + Pedicure", "Mãos e pés", "Mãos e pés no mesmo atendimento.",
     "O cuidado completo das mãos e dos pés em um único horário.", 7000, 95, "manicure_pedicure"),
    ("Esmaltação em gel", "Gel", "Brilho intenso e maior durabilidade.",
     "Preparação da unha, aplicação do esmalte em gel em camadas curadas em cabine e finalização.", 5000, 90, "esmaltacaoemGel"),
    ("Alongamento de unhas", "Alongamento", "Comprimento e formato sob medida.",
     "Construção do alongamento com a técnica indicada para o seu tipo de unha e o seu estilo.", None, 150, "esmaltacaoemGel"),
    ("Manutenção de alongamento", "Alongamento", "Preenchimento e correção para manter o resultado.",
     "Preenchimento do crescimento, ajuste do formato e renovação do acabamento.", None, 90, "moldetips"),
    ("Molde F1", "Alongamento", "Alongamento construído sobre molde, com curvatura uniforme.",
     "A unha é moldada com apoio do molde F1 e depois lixada e finalizada.", 9000, 120, "moldeF1"),
    ("Molde Tips", "Alongamento", "Alongamento com tips para um formato preciso.",
     "Aplicação da tip, construção com gel, lixamento e finalização.", 9000, 120, "moldetips"),
]


def run(q):
    if q("SELECT 1 AS x FROM services LIMIT 1") or q("SELECT 1 AS x FROM settings WHERE key='seeded'"):
        return
    images = {}
    for path in sorted(HERE.glob("*.webp")):
        images[path.stem] = q("INSERT INTO images (mime, data) VALUES ('image/webp', %s) RETURNING id",
                              (path.read_bytes(),))[0]["id"]
    for sort, (name, cat, short, details, price, minutes, photo) in enumerate(SERVICES, 1):
        q("INSERT INTO services (name, category, short, details, price_cents, duration_min, image_id, sort) "
          "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", (name, cat, short, details, price, minutes, images[photo], sort * 10))
    for sort, (photo, title, cat) in enumerate((
            ("moldetips", "Francesinha azul-marinho", "Alongamento"),
            ("esmaltacaoemGel", "Vermelho com brilho", "Nail art"),
            ("manicure", "Tons rosados com glitter", "Mãos"),
            ("pedicure", "Francesinha nos pés", "Pés"),
            ("moldeF1", "Construção em molde F1", "Alongamento"),
            ("manicure_pedicure", "Mãos e pés combinando", "Mãos e pés")), 1):
        q("INSERT INTO gallery (image_id, title, category, home, sort) VALUES (%s,%s,%s,0,%s)",
          (images[photo], title, cat, sort * 10))
    for weekday in range(6):  # segunda a sábado
        for start, end in ((540, 720), (840, 1080)):
            q("INSERT INTO hours (weekday, start_min, end_min) VALUES (%s,%s,%s)", (weekday, start, end))
    q("INSERT INTO settings (key, value) VALUES ('seeded', '1')")
