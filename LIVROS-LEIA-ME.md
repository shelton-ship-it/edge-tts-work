# Livros (Ave Maria Mater Dei)

Para gerar: GitHub > Actions > BOOK > Run workflow > livro = `guia-confissao`.
O PDF e o arquivo de créditos ficam em "Artifacts" (guarde, expira em 14 dias).

Para criar outro livro: copie `books/guia-confissao.json`, mude o conteúdo e rode o BOOK com o novo nome.
O código (`scripts/build_book.py`, `scripts/book.css`) não precisa mudar.

Tipos de bloco: p, h, ul, ol, q (exame com quadradinhos), box (saiba/dica/atencao), verse (ref da Bíblia),
prayer, dialog, lines, table, steps, faq. Referência bíblica: "Lc 15,17-24".

Regras automáticas:
- Texto bíblico vem do JSON da Bíblia Figueiredo, literal. Versículos "não conferidos" fazem o build falhar (troque o trecho).
- Imagens só do Commons com licença Domínio Público ou CC0; a página de créditos é montada sozinha.
- Sem rede/Commons o livro sai sem as pinturas (aviso no log).

Relatório de imagens: out/<livro>-imagens.txt mostra, para cada espaço, a obra escolhida ou 'SEM IMAGEM'.
Se algum espaço ficar sem imagem, mande o relatório e ajustamos as buscas (campo q/any/none no JSON).
Tipos novos: image (imagem no texto), plate (estampa de página inteira, em sections).
