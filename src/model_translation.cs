using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Xml.Linq;

namespace RevisionDesk {
public static class ModelTranslation {
 public static readonly string[] Providers={"youdaoPro","youdaoLite","qwen-mt-plus","qwen-mt-flash","qwen-mt-lite"};
 public static bool Supported(string provider){return Providers.Contains(provider);}
 public const string DefaultQwenEndpoint="https://dashscope.aliyuncs.com";
 public static string QwenEndpoint(string value){
  if(String.IsNullOrWhiteSpace(value))value=DefaultQwenEndpoint;
  Uri uri;
  if(!Uri.TryCreate(value,UriKind.Absolute,out uri)||uri.Scheme!="https"||!uri.IsDefaultPort||
     uri.UserInfo.Length!=0||uri.Query.Length!=0||uri.Fragment.Length!=0||
     !new[]{"/","/compatible-mode/v1","/compatible-mode/v1/","/compatible-mode/v1/chat/completions"}.Contains(uri.AbsolutePath)||
     !Regex.IsMatch(uri.IdnHost,@"^(?:dashscope(?:-intl)?\.aliyuncs\.com|[a-z0-9-]+\.(?:cn-beijing|cn-hongkong|ap-southeast-1|us-east-1)\.maas\.aliyuncs\.com)$"))
   throw new IOException("请填写百炼控制台的 HTTPS 地域请求地址。");
  return uri.GetLeftPart(UriPartial.Authority)+"/compatible-mode/v1/chat/completions";
 }
 public static Dictionary<string,string> YoudaoFields(string model,string id,string key,string text,string from,string to,string salt,string timestamp){
  var fields=DomesticTranslation.Fields(false,id,key,text,from,to,salt,timestamp);
  fields.Remove("q");fields["i"]=text;
  fields["handleOption"]=model=="youdaoLite"?"3":"0";
  fields["streamType"]="full";
  return fields;
 }
 public static string YoudaoResult(string stream){
  string translated=null;
  var json=new JavaScriptSerializer();
  using(var reader=new StringReader(stream)){
   string line;
   while((line=reader.ReadLine())!=null){
    line=line.Trim();
    if(line.StartsWith("data:",StringComparison.Ordinal))line=line.Substring(5).TrimStart();
    if(!line.StartsWith("{",StringComparison.Ordinal))continue;
    var item=json.Deserialize<Dictionary<string,object>>(line);
    object code,data,full;
    if(item.TryGetValue("code",out code)&&Convert.ToString(code)!="0")
     throw new IOException("有道大模型返回错误 "+Convert.ToString(code)+"。请检查应用是否已绑定大模型文本翻译服务。");
    if(item.TryGetValue("data",out data)&&data is Dictionary<string,object>&&
       ((Dictionary<string,object>)data).TryGetValue("transFull",out full))
     translated=Convert.ToString(full);
   }
  }
  if(String.IsNullOrWhiteSpace(translated))throw new IOException("有道大模型未返回译文。");
  return translated;
 }
 public static string QwenResult(string raw){
  var response=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(raw);
  object choices,message,content;
  if(response.TryGetValue("choices",out choices)&&choices is IList&&((IList)choices).Count>0){
   var first=((IList)choices)[0] as Dictionary<string,object>;
   if(first!=null&&first.TryGetValue("message",out message)&&message is Dictionary<string,object>&&
      ((Dictionary<string,object>)message).TryGetValue("content",out content)&&!String.IsNullOrWhiteSpace(Convert.ToString(content)))
    return Convert.ToString(content);
  }
  throw new IOException("阿里云百炼未返回译文。");
 }
 static string Language(string code){return code=="zh-CN"?"Chinese":code=="en"?"English":code;}
 public static string Translate(XElement config,string provider,string text,string from,string to){
  if(!DomesticTranslation.Configured(config,provider))throw new IOException("请在翻译设置中配置 "+TranslationQuota.Name(provider)+" 的凭据。");
  string owner=TranslationQuota.CredentialsProvider(provider),key=DomesticTranslation.ReadSecret(config,owner);
  var json=new JavaScriptSerializer();
  var results=new List<string>();
  foreach(string chunk in Files.EnglishChunks(text,4800)){
   if(owner=="youdao"){
    string now=DateTimeOffset.UtcNow.ToUnixTimeSeconds().ToString(CultureInfo.InvariantCulture);
    var fields=YoudaoFields(provider,(string)config.Attribute("youdaoId"),key,chunk,from,to,Guid.NewGuid().ToString("N"),now);
    string stream=DomesticTranslation.PostText("https://openapi.youdao.com/proxy/http/llm-trans",
     DomesticTranslation.Form(fields),"application/x-www-form-urlencoded; charset=UTF-8");
    results.Add(YoudaoResult(stream));
   }else{
    var body=new {model=provider,messages=new[]{new {role="user",content=chunk}},
     translation_options=new {source_lang=Language(from),target_lang=Language(to)}};
    var url=QwenEndpoint((string)config.Attribute("qwenEndpoint"));
    results.Add(QwenResult(DomesticTranslation.PostText(url,Encoding.UTF8.GetBytes(json.Serialize(body)),"application/json",key)));
   }
  }
  return String.Join("\n",results);
 }
}
}
