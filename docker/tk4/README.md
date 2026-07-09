# TK4- local archive

A imagem pode ser construida sem o ZIP:

```powershell
podman build -t cobol .
```

Por padrao, o container compila e executa `/workspace/src/VALIDA-CPF.cbl`.

Coloque aqui o arquivo `.zip` do TK4-/MVS 3.8j somente quando quiser iniciar o
ambiente TK4/Hercules. Ao iniciar nesse modo, monte o projeto em `/workspace`
para que o script encontre automaticamente o primeiro `*.zip` nesta pasta:

```powershell
podman run --rm -it -p 3270:3270 -p 8038:8038 -p 3505:3505 -v "${PWD}:/workspace" cobol start-tk4
```

O arquivo local e obrigatorio em tempo de execucao porque o host historico
`wotho.ethz.ch` pode falhar na resolucao de DNS.
