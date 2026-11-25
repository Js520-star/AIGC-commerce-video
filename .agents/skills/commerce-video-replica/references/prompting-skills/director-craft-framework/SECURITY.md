# 安全说明

公开版不应包含 API key、token、secret、密码、私钥、原始素材、转写全文、运行日志或本机绝对路径密集文件。

二次发布前建议运行：

```powershell
rg -n -i --hidden --glob '!**/.git/**' "(api[_-]?key|secret|token|authorization|bearer|password|private_key|github_pat_|ghp_|sk-[A-Za-z0-9])" .
rg -n "C:\\\\Users\\\\|D:\\\\|E:\\\\|/Users/|/home/" .
```
